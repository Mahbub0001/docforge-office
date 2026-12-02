from __future__ import annotations

import io
import zipfile
from pathlib import Path

import msoffcrypto
import olefile
import pikepdf
import pymupdf
from PIL import Image, UnidentifiedImageError

from app.models.schemas import InspectFileResult, ToolId
from app.services.text_utils import sanitize_display_filename

_OLE2_MAGIC = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"
_ZIP_MAGIC = b"PK\x03\x04"

_IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"}
_PIL_TO_FORMAT = {
    "PNG": ("png", "image/png"),
    "JPEG": ("jpg", "image/jpeg"),
    "WEBP": ("webp", "image/webp"),
    "BMP": ("bmp", "image/bmp"),
    "TIFF": ("tiff", "image/tiff"),
}

_FORMAT_MIMES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "ppt": "application/vnd.ms-powerpoint",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
}

_LEGACY_ENCRYPTED_MSG = (
    "Legacy encrypted binary Office files cannot be unlocked automatically—"
    "please remove the password or save as .docx/.xlsx/.pptx first."
)


def _recommended_tools_for(fmt: str) -> list[ToolId]:
    mapping: dict[str, list[ToolId]] = {
        "docx": [ToolId.docx_to_pdf, ToolId.docx_to_pptx],
        "doc": [ToolId.docx_to_pdf],
        "pptx": [ToolId.pptx_to_pdf],
        "ppt": [ToolId.pptx_to_pdf],
        "xlsx": [ToolId.xlsx_to_pdf],
        "xls": [ToolId.xlsx_to_pdf],
        "pdf": [
            ToolId.pdf_to_docx,
            ToolId.pdf_to_pptx,
            ToolId.pdf_to_images,
            ToolId.split_pdf,
            ToolId.compress_pdf,
            ToolId.merge_pdf,
        ],
        "png": [ToolId.images_to_pdf],
        "jpg": [ToolId.images_to_pdf],
        "webp": [ToolId.images_to_pdf],
        "bmp": [ToolId.images_to_pdf],
        "tiff": [ToolId.images_to_pdf],
    }
    return mapping.get(fmt, [])


def _inspect_pdf(data: bytes, display_name: str) -> InspectFileResult:
    size_bytes = len(data)
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        return InspectFileResult(
            filename=display_name,
            size_bytes=size_bytes,
            detected_format="pdf",
            mime_type=_FORMAT_MIMES["pdf"],
            is_valid=False,
            error=f"Corrupted or unreadable PDF: {exc}",
        )

    try:
        is_encrypted = bool(doc.needs_pass)
        if not is_encrypted:
            # Double-check with pikepdf in case user password is empty or owner-restricted
            try:
                with pikepdf.open(io.BytesIO(data)):
                    pass
            except pikepdf.PasswordError:
                is_encrypted = True
            except Exception:
                pass

        if is_encrypted:
            return InspectFileResult(
                filename=display_name,
                size_bytes=size_bytes,
                detected_format="pdf",
                mime_type=_FORMAT_MIMES["pdf"],
                is_valid=True,
                is_encrypted=True,
                encryption_kind="pdf",
                page_count=len(doc) if not doc.needs_pass else None,
                warnings=["Password-protected PDF — enter password to unlock before converting."],
                recommended_tools=_recommended_tools_for("pdf"),
            )

        page_count = len(doc)
        if page_count == 0:
            return InspectFileResult(
                filename=display_name,
                size_bytes=size_bytes,
                detected_format="pdf",
                mime_type=_FORMAT_MIMES["pdf"],
                is_valid=False,
                error="PDF contains 0 pages.",
            )

        sample_indices = (
            list(range(page_count))
            if page_count <= 25
            else [int(i * (page_count - 1) / 24) for i in range(25)]
        )
        total_chars = 0
        scanned_pages = 0
        text_pages = 0

        for idx in sample_indices:
            page = doc[idx]
            non_ws = len("".join(page.get_text("text").split()))
            total_chars += non_ws
            has_images = len(page.get_images(full=False)) > 0
            if non_ws < 20 and has_images:
                scanned_pages += 1
            elif non_ws >= 20:
                text_pages += 1

        avg_chars = total_chars / len(sample_indices)
        if avg_chars < 20 and scanned_pages > 0 and text_pages == 0:
            pdf_type = "scanned"
            warnings = ["Scanned PDF detected — enable OCR for editable text."]
        elif scanned_pages > 0 and text_pages > 0:
            pdf_type = "hybrid"
            warnings = ["Hybrid PDF detected (mixed text and scanned pages) — enable OCR if needed."]
        else:
            pdf_type = "native_text"
            warnings = []

        return InspectFileResult(
            filename=display_name,
            size_bytes=size_bytes,
            detected_format="pdf",
            mime_type=_FORMAT_MIMES["pdf"],
            is_valid=True,
            page_count=page_count,
            pdf_type=pdf_type,
            warnings=warnings,
            recommended_tools=_recommended_tools_for("pdf"),
        )
    finally:
        doc.close()


def _inspect_zip_ooxml(data: bytes, display_name: str, ext: str) -> InspectFileResult:
    size_bytes = len(data)
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            names = set(zf.namelist())
    except zipfile.BadZipFile:
        return InspectFileResult(
            filename=display_name,
            size_bytes=size_bytes,
            detected_format=ext or "zip",
            mime_type="application/octet-stream",
            is_valid=False,
            error="Corrupted Office OOXML archive.",
        )

    detected: str | None = None
    if "word/document.xml" in names:
        detected = "docx"
    elif "ppt/presentation.xml" in names:
        detected = "pptx"
    elif "xl/workbook.xml" in names:
        detected = "xlsx"

    if detected is None:
        return InspectFileResult(
            filename=display_name,
            size_bytes=size_bytes,
            detected_format=ext or "unknown",
            mime_type="application/octet-stream",
            is_valid=False,
            error="ZIP archive is not a recognized Office (.docx/.pptx/.xlsx) document.",
        )

    warnings: list[str] = []
    if ext and ext != detected:
        warnings.append(f"File extension '.{ext}' differs from detected format '.{detected}'.")

    return InspectFileResult(
        filename=display_name,
        size_bytes=size_bytes,
        detected_format=detected,
        mime_type=_FORMAT_MIMES[detected],
        is_valid=True,
        warnings=warnings,
        recommended_tools=_recommended_tools_for(detected),
    )


def _inspect_ole2(data: bytes, display_name: str, ext: str) -> InspectFileResult:
    size_bytes = len(data)
    has_encrypted_pkg = False
    has_word = False
    has_ppt = False
    has_xls = False

    try:
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            has_encrypted_pkg = ole.exists("EncryptedPackage")
            has_word = ole.exists("WordDocument")
            has_ppt = ole.exists("PowerPoint Document")
            has_xls = ole.exists("Workbook") or ole.exists("Book")
    except Exception:
        return InspectFileResult(
            filename=display_name,
            size_bytes=size_bytes,
            detected_format=ext or "ole2",
            mime_type="application/octet-stream",
            is_valid=False,
            error="Corrupted OLE2 compound Office file.",
        )

    is_encrypted = has_encrypted_pkg
    if not is_encrypted:
        try:
            office_file = msoffcrypto.OfficeFile(io.BytesIO(data))
            is_encrypted = bool(office_file.is_encrypted())
        except Exception:
            pass

    if is_encrypted:
        if ext in {"docx", "xlsx", "pptx"} or (has_encrypted_pkg and ext not in {"doc", "xls", "ppt"}):
            fmt = ext if ext in {"docx", "xlsx", "pptx"} else "docx"
            return InspectFileResult(
                filename=display_name,
                size_bytes=size_bytes,
                detected_format=fmt,
                mime_type=_FORMAT_MIMES[fmt],
                is_valid=True,
                is_encrypted=True,
                encryption_kind="ooxml",
                warnings=["Encrypted Office document — enter password to unlock before converting."],
                recommended_tools=_recommended_tools_for(fmt),
            )
        legacy_fmt = ext if ext in {"doc", "xls", "ppt"} else "doc"
        return InspectFileResult(
            filename=display_name,
            size_bytes=size_bytes,
            detected_format=legacy_fmt,
            mime_type=_FORMAT_MIMES[legacy_fmt],
            is_valid=False,
            is_encrypted=True,
            encryption_kind="legacy_office",
            error=_LEGACY_ENCRYPTED_MSG,
            unsupported_reason=_LEGACY_ENCRYPTED_MSG,
        )

    detected: str | None = None
    if has_word:
        detected = "doc"
    elif has_ppt:
        detected = "ppt"
    elif has_xls:
        detected = "xls"

    if detected is None:
        return InspectFileResult(
            filename=display_name,
            size_bytes=size_bytes,
            detected_format=ext or "ole2",
            mime_type="application/octet-stream",
            is_valid=False,
            error="Unrecognized OLE2 file; missing Word, PowerPoint, or Excel streams.",
        )

    return InspectFileResult(
        filename=display_name,
        size_bytes=size_bytes,
        detected_format=detected,
        mime_type=_FORMAT_MIMES[detected],
        is_valid=True,
        recommended_tools=_recommended_tools_for(detected),
    )


def _inspect_image(data: bytes, display_name: str, ext: str) -> InspectFileResult:
    size_bytes = len(data)
    try:
        with Image.open(io.BytesIO(data)) as img:
            pil_format = img.format
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        return InspectFileResult(
            filename=display_name,
            size_bytes=size_bytes,
            detected_format=ext or "image",
            mime_type="application/octet-stream",
            is_valid=False,
            error=f"Invalid or corrupted image file: {exc}",
        )

    if pil_format not in _PIL_TO_FORMAT:
        return InspectFileResult(
            filename=display_name,
            size_bytes=size_bytes,
            detected_format=ext or (pil_format or "image").lower(),
            mime_type="application/octet-stream",
            is_valid=False,
            error=f"Unsupported image format '{pil_format}'. Use PNG, JPG, WEBP, BMP, or TIFF.",
        )

    fmt, mime = _PIL_TO_FORMAT[pil_format]
    return InspectFileResult(
        filename=display_name,
        size_bytes=size_bytes,
        detected_format=fmt,
        mime_type=mime,
        is_valid=True,
        page_count=1,
        recommended_tools=_recommended_tools_for(fmt),
    )


def inspect_file_bytes(data: bytes, filename: str) -> InspectFileResult:
    """Inspect file bytes via magic signatures, container verification, encryption & PDF density."""
    display_name = sanitize_display_filename(filename)
    size_bytes = len(data)
    ext = Path(display_name).suffix.lower().lstrip(".")

    if size_bytes == 0:
        return InspectFileResult(
            filename=display_name,
            size_bytes=0,
            detected_format=ext or "unknown",
            mime_type="application/octet-stream",
            is_valid=False,
            error="File is empty (0 bytes).",
        )

    head = data[:1024]
    if head.lstrip().startswith(b"%PDF-"):
        return _inspect_pdf(data, display_name)

    if data.startswith(_OLE2_MAGIC):
        return _inspect_ole2(data, display_name, ext)

    if data.startswith(_ZIP_MAGIC):
        return _inspect_zip_ooxml(data, display_name, ext)

    if ext in _IMAGE_EXTS or head.startswith(
        (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF", b"BM", b"II*\x00", b"MM\x00*")
    ):
        return _inspect_image(data, display_name, ext)

    return InspectFileResult(
        filename=display_name,
        size_bytes=size_bytes,
        detected_format=ext or "unknown",
        mime_type="application/octet-stream",
        is_valid=False,
        error=(
            f"Unsupported or corrupted file '{display_name}': "
            "content signature does not match PDF, Office, or supported image formats."
        ),
    )

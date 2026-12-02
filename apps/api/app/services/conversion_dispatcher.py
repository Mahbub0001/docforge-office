from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Settings
from app.models.schemas import CapabilitiesResponse, ConversionOptions, ToolId
from app.services.converters.doc_to_pptx import convert_docx_to_pptx
from app.services.converters.images_pdf import convert_images_to_pdf, convert_pdf_to_images
from app.services.converters.office_to_pdf import convert_office_to_pdf
from app.services.converters.pdf_ops import compress_pdf, merge_pdfs, split_pdf
from app.services.converters.pdf_to_docx import convert_pdf_to_docx
from app.services.converters.pdf_to_pptx import convert_pdf_to_pptx
from app.services.exceptions import ConversionError
from app.services.text_utils import sanitize_display_filename

_MIME_PDF = "application/pdf"
_MIME_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_MIME_PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def infer_default_tool(detected_format: str) -> ToolId:
    """Pick the flagship default tool for Smart Convert when none is explicitly given."""
    fmt = detected_format.lower().lstrip(".")
    mapping = {
        "docx": ToolId.docx_to_pdf,
        "doc": ToolId.docx_to_pdf,
        "pptx": ToolId.pptx_to_pdf,
        "ppt": ToolId.pptx_to_pdf,
        "xlsx": ToolId.xlsx_to_pdf,
        "xls": ToolId.xlsx_to_pdf,
        "pdf": ToolId.pdf_to_docx,
        "png": ToolId.images_to_pdf,
        "jpg": ToolId.images_to_pdf,
        "jpeg": ToolId.images_to_pdf,
        "webp": ToolId.images_to_pdf,
        "bmp": ToolId.images_to_pdf,
        "tiff": ToolId.images_to_pdf,
    }
    if fmt not in mapping:
        raise ConversionError(f"No default conversion available for format '.{fmt}'.")
    return mapping[fmt]


def run_tool_conversion(
    tool_id: ToolId,
    input_paths: list[Path],
    display_names: list[str],
    output_dir: Path,
    options: ConversionOptions,
    capabilities: CapabilitiesResponse,
    settings: Settings,
) -> tuple[Path, str, str, dict[str, Any], list[str]]:
    """Execute any supported conversion tool and return (output_path, display_filename, mime, stats, warnings)."""
    if not input_paths:
        raise ConversionError("No input files provided for conversion.")

    output_dir.mkdir(parents=True, exist_ok=True)
    primary_display = sanitize_display_filename(display_names[0])
    stem = Path(primary_display).stem or "document"
    warnings: list[str] = []

    if tool_id in {ToolId.docx_to_pdf, ToolId.pptx_to_pdf, ToolId.xlsx_to_pdf}:
        src = input_paths[0]
        src_ext = src.suffix.lower().lstrip(".")
        if tool_id == ToolId.docx_to_pdf and src_ext not in {"docx", "doc"}:
            raise ConversionError(f"Expected .docx/.doc for {tool_id.value}, got '.{src_ext}'.")
        if tool_id == ToolId.pptx_to_pdf and src_ext not in {"pptx", "ppt"}:
            raise ConversionError(f"Expected .pptx/.ppt for {tool_id.value}, got '.{src_ext}'.")
        if tool_id == ToolId.xlsx_to_pdf and src_ext not in {"xlsx", "xls"}:
            raise ConversionError(f"Expected .xlsx/.xls for {tool_id.value}, got '.{src_ext}'.")
        out_path = output_dir / "result.pdf"
        stats = convert_office_to_pdf(src, out_path, src_ext, options, capabilities, settings)
        return out_path, f"{stem}.pdf", _MIME_PDF, stats, warnings

    if tool_id == ToolId.docx_to_pptx:
        out_path = output_dir / "result.pptx"
        stats = convert_docx_to_pptx(input_paths[0], out_path, options, capabilities, settings)
        warnings = list(stats.pop("warnings", []))
        return out_path, f"{stem}.pptx", _MIME_PPTX, stats, warnings

    if tool_id == ToolId.pdf_to_docx:
        out_path = output_dir / "result.docx"
        stats = convert_pdf_to_docx(input_paths[0], out_path, options, capabilities)
        warnings = list(stats.pop("warnings", []))
        return out_path, f"{stem}.docx", _MIME_DOCX, stats, warnings

    if tool_id == ToolId.pdf_to_pptx:
        out_path = output_dir / "result.pptx"
        stats = convert_pdf_to_pptx(input_paths[0], out_path, options, capabilities)
        warnings = list(stats.pop("warnings", []))
        return out_path, f"{stem}.pptx", _MIME_PPTX, stats, warnings

    if tool_id == ToolId.images_to_pdf:
        out_path = output_dir / "result.pdf"
        stats = convert_images_to_pdf(input_paths, out_path, options)
        out_name = f"{stem}.pdf" if len(input_paths) == 1 else "images_bundle.pdf"
        return out_path, out_name, _MIME_PDF, stats, warnings

    if tool_id == ToolId.pdf_to_images:
        safe_stem = Path(input_paths[0].name).stem
        out_path, mime = convert_pdf_to_images(input_paths[0], output_dir, safe_stem, options)
        display_out = (
            f"{stem}_page_001{out_path.suffix}" if mime != "application/zip" else f"{stem}_images.zip"
        )
        return out_path, display_out, mime, {"size_bytes": out_path.stat().st_size}, warnings

    if tool_id == ToolId.merge_pdf:
        out_path = output_dir / "merged.pdf"
        per_ranges = options.per_file_ranges or [None] * len(input_paths)
        pairs = [
            (p, per_ranges[idx] if idx < len(per_ranges) else None)
            for idx, p in enumerate(input_paths)
        ]
        passwords = options.passwords
        if not passwords and options.password:
            passwords = [options.password] + [None] * max(0, len(input_paths) - 1)
        stats = merge_pdfs(pairs, out_path, passwords=passwords)
        return out_path, "merged.pdf", _MIME_PDF, stats, warnings

    if tool_id == ToolId.split_pdf:
        safe_stem = Path(input_paths[0].name).stem
        out_path, mime = split_pdf(input_paths[0], output_dir, safe_stem, options)
        display_out = f"{stem}_part_01.pdf" if mime == _MIME_PDF else f"{stem}_split.zip"
        return out_path, display_out, mime, {"size_bytes": out_path.stat().st_size}, warnings

    if tool_id == ToolId.compress_pdf:
        out_path = output_dir / "compressed.pdf"
        stats = compress_pdf(input_paths[0], out_path, options)
        return out_path, f"{stem}.pdf", _MIME_PDF, stats, warnings

    raise ConversionError(f"Unsupported tool '{tool_id}'.")

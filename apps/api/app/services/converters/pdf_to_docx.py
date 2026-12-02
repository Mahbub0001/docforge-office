from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

import pikepdf
import pymupdf
from docx import Document
from docx.shared import Inches
from pdf2docx import Converter

from app.models.schemas import CapabilitiesResponse, ConversionOptions
from app.services.exceptions import ConversionError, NeedsPasswordError
from app.services.ocr_service import run_ocr_on_image
from app.services.text_utils import parse_page_ranges, sanitize_xml_text

__all__ = [
    "NeedsPasswordError",
    "convert_pdf_to_docx",
    "sanitize_docx_xml_in_place",
    "unlock_pdf",
]


def unlock_pdf(
    input_path: Path,
    output_path: Path,
    password: str | None = None,
    file_index: int = 0,
) -> Path:
    """Open a possibly encrypted PDF using pikepdf and write an unlocked copy to output_path."""
    try:
        with pikepdf.open(input_path, password=password or "") as pdf:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            pdf.save(output_path)
            return output_path
    except pikepdf.PasswordError as exc:
        msg = (
            "Incorrect password for PDF document."
            if password
            else "Password required to unlock PDF document."
        )
        raise NeedsPasswordError("pdf", msg, file_index=file_index) from exc
    except Exception as exc:
        raise ConversionError(f"Failed to read PDF file '{input_path.name}': {exc}") from exc


def sanitize_docx_xml_in_place(docx_path: Path) -> None:
    """Scrub XML-illegal control chars across paragraphs, tables, headers, and footers."""
    doc = Document(docx_path)

    def _clean_paragraphs(paragraphs) -> None:
        for para in paragraphs:
            for run in para.runs:
                cleaned = sanitize_xml_text(run.text)
                if cleaned != run.text:
                    run.text = cleaned

    def _clean_tables(tables) -> None:
        for table in tables:
            for row in table.rows:
                for cell in row.cells:
                    _clean_paragraphs(cell.paragraphs)
                    _clean_tables(cell.tables)

    _clean_paragraphs(doc.paragraphs)
    _clean_tables(doc.tables)
    for section in doc.sections:
        for hdr_ftr in (section.header, section.footer):
            _clean_paragraphs(hdr_ftr.paragraphs)
            _clean_tables(hdr_ftr.tables)

    doc.save(docx_path)


def _page_is_scanned(page: pymupdf.Page) -> bool:
    non_ws = len("".join(page.get_text("text").split()))
    return non_ws < 20 and len(page.get_images(full=False)) > 0


def _build_docx_from_scanned_pages(
    pdf_doc: pymupdf.Document,
    output_path: Path,
    options: ConversionOptions,
    capabilities: CapabilitiesResponse,
) -> tuple[list[str], str]:
    doc = Document()
    warnings: list[str] = []
    engine_used = "page_images"

    if not options.ocr_enabled:
        warnings.append("Converted as page images (OCR disabled).")
        for idx in range(len(pdf_doc)):
            page = pdf_doc[idx]
            pix = page.get_pixmap(dpi=150)
            img_path = output_path.parent / f"_scan_p{idx + 1}.png"
            pix.save(str(img_path))
            try:
                doc.add_picture(str(img_path), width=Inches(6.2))
            finally:
                img_path.unlink(missing_ok=True)
            if idx < len(pdf_doc) - 1:
                doc.add_page_break()
    else:
        engine_used = f"ocr_{options.ocr_language}"
        zoom = 250 / 72.0
        matrix = pymupdf.Matrix(zoom, zoom)
        for idx in range(len(pdf_doc)):
            page = pdf_doc[idx]
            pix = page.get_pixmap(matrix=matrix)
            ocr_res = run_ocr_on_image(pix.tobytes("png"), options.ocr_language, capabilities)
            engine_used = ocr_res.engine_used
            if not ocr_res.lines:
                doc.add_paragraph(f"[Page {idx + 1}: No readable text detected]")
            else:
                heights = [ln.bbox[3] - ln.bbox[1] for ln in ocr_res.lines]
                median_h = sorted(heights)[len(heights) // 2] if heights else 24.0
                for ln in ocr_res.lines:
                    line_h = ln.bbox[3] - ln.bbox[1]
                    text = sanitize_xml_text(ln.text)
                    if line_h > max(28.0, median_h * 1.35) and len(text) < 90:
                        doc.add_heading(text, level=2)
                    else:
                        doc.add_paragraph(text)
            if idx < len(pdf_doc) - 1:
                doc.add_page_break()

    doc.save(output_path)
    return warnings, engine_used


def _build_hybrid_docx(
    pdf_doc: pymupdf.Document,
    sliced_pdf_path: Path,
    output_path: Path,
    options: ConversionOptions,
    capabilities: CapabilitiesResponse,
    work_dir: Path,
) -> tuple[list[str], str]:
    """Convert native pages cleanly and OCR scanned pages if hybrid + OCR enabled."""
    warnings: list[str] = []
    doc = Document()
    zoom = 250 / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)
    engine_used = "hybrid_ocr"

    for idx in range(len(pdf_doc)):
        page = pdf_doc[idx]
        if _page_is_scanned(page):
            pix = page.get_pixmap(matrix=matrix)
            ocr_res = run_ocr_on_image(pix.tobytes("png"), options.ocr_language, capabilities)
            engine_used = ocr_res.engine_used
            for ln in ocr_res.lines:
                doc.add_paragraph(sanitize_xml_text(ln.text))
        else:
            raw_text = sanitize_xml_text(page.get_text("text"))
            for block in raw_text.splitlines():
                line = block.strip()
                if line:
                    doc.add_paragraph(line)
        if idx < len(pdf_doc) - 1:
            doc.add_page_break()

    doc.save(output_path)
    return warnings, engine_used


def convert_pdf_to_docx(
    input_path: Path,
    output_path: Path,
    options: ConversionOptions,
    capabilities: CapabilitiesResponse,
) -> dict[str, Any]:
    """Convert native, scanned, or password-protected PDF to a sanitized .docx file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []

    with tempfile.TemporaryDirectory(prefix="docforge_pdf2docx_") as tmp:
        tmp_dir = Path(tmp)
        unlocked_pdf = unlock_pdf(input_path, tmp_dir / "unlocked.pdf", options.password)

        with pymupdf.open(unlocked_pdf) as src_doc:
            total_pages = len(src_doc)
            if total_pages == 0:
                raise ConversionError("PDF contains 0 pages.")

            effective_pdf_path = unlocked_pdf
            if options.page_range:
                selected_pages = parse_page_ranges(options.page_range, total_pages)
                sliced = pymupdf.open()
                for page_num in selected_pages:
                    sliced.insert_pdf(src_doc, from_page=page_num - 1, to_page=page_num - 1)
                effective_pdf_path = tmp_dir / "sliced.pdf"
                sliced.save(effective_pdf_path)
                sliced.close()

        with pymupdf.open(effective_pdf_path) as eff_doc:
            eff_pages = len(eff_doc)
            scanned_flags = [_page_is_scanned(eff_doc[i]) for i in range(eff_pages)]
            all_scanned = all(scanned_flags)
            any_scanned = any(scanned_flags)

            if all_scanned:
                scan_warnings, engine_used = _build_docx_from_scanned_pages(
                    eff_doc, output_path, options, capabilities
                )
                warnings.extend(scan_warnings)
            elif any_scanned and options.ocr_enabled:
                hyb_warnings, engine_used = _build_hybrid_docx(
                    eff_doc, effective_pdf_path, output_path, options, capabilities, tmp_dir
                )
                warnings.extend(hyb_warnings)
            else:
                if any_scanned and not options.ocr_enabled:
                    warnings.append("Some pages appear scanned (OCR disabled).")
                engine_used = "pdf2docx"
                raw_docx = tmp_dir / "converted.docx"
                try:
                    cv = Converter(str(effective_pdf_path))
                    try:
                        cv.convert(str(raw_docx))
                    finally:
                        cv.close()
                except Exception:
                    # Fallback to sanitized PyMuPDF text extraction if pdf2docx crashes on malformed PDFs/control chars
                    warnings.append(
                        "Layout converter hit an edge case; recovered structured text paragraphs cleanly."
                    )
                    fallback_doc = Document()
                    for i in range(eff_pages):
                        text = sanitize_xml_text(eff_doc[i].get_text("text"))
                        for line in text.splitlines():
                            if line.strip():
                                fallback_doc.add_paragraph(line)
                        if i < eff_pages - 1:
                            fallback_doc.add_page_break()
                    fallback_doc.save(raw_docx)

                shutil.move(str(raw_docx), str(output_path))
                sanitize_docx_xml_in_place(output_path)

    return {
        "engine_used": engine_used,
        "page_count": eff_pages,
        "warnings": warnings,
        "size_bytes": output_path.stat().st_size,
    }

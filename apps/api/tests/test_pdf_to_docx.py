import io
from pathlib import Path

import pikepdf
import pymupdf
import pytest
from docx import Document
from PIL import Image, ImageDraw, ImageFont

from app.config import Settings
from app.models.schemas import (
    CapabilitiesResponse,
    ConversionOptions,
    EngineCapabilities,
    OcrCapabilities,
)
from app.services.capabilities import detect_capabilities
from app.services.converters.pdf_to_docx import (
    NeedsPasswordError,
    convert_pdf_to_docx,
    unlock_pdf,
)
from app.services.exceptions import ConversionError
from app.services.ocr_service import run_ocr_on_image


def _make_scanned_pdf_with_text(path: Path, text_lines: list[str]) -> None:
    img = Image.new("RGB", (1200, 600), color="white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except OSError:
        font = ImageFont.load_default(size=42)
    y = 80
    for line in text_lines:
        draw.text((80, y), line, fill="black", font=font)
        y += 90

    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=300)
    page.insert_image(page.rect, stream=img_buf.getvalue())
    doc.save(path)
    doc.close()


def test_native_pdf_with_control_chars_converts_to_valid_docx(tmp_path: Path):
    pdf_path = tmp_path / "native.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Quarterly Operations Report", fontsize=18)
    # Include control chars in PDF text plus normal multiline text
    page.insert_text((72, 120), "Revenue\x00\x0b Summary: $450,000 USD", fontsize=12)
    page.insert_text((72, 145), "Bangla UTF-8 line: বার্ষিক প্রতিবেদন", fontsize=12)
    doc.save(pdf_path)
    doc.close()

    out_docx = tmp_path / "native.docx"
    caps = detect_capabilities(Settings())
    meta = convert_pdf_to_docx(pdf_path, out_docx, ConversionOptions(), caps)
    assert out_docx.is_file() and out_docx.stat().st_size > 0
    assert meta["page_count"] == 1

    opened = Document(out_docx)
    full_text = "\n".join(p.text for p in opened.paragraphs)
    assert "Quarterly Operations Report" in full_text
    assert "Summary" in full_text
    assert "\x00" not in full_text and "\x0b" not in full_text


def test_encrypted_pdf_needs_password_then_unlocks(tmp_path: Path):
    raw_pdf = tmp_path / "raw.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Confidential Board Minutes 2026")
    doc.save(raw_pdf)
    doc.close()

    enc_pdf = tmp_path / "locked.pdf"
    with pikepdf.open(raw_pdf) as pdf:
        pdf.save(
            enc_pdf,
            encryption=pikepdf.Encryption(user="pdfpass", owner="ownerpass", R=6),
        )

    caps = detect_capabilities(Settings())
    out_docx = tmp_path / "unlocked.docx"

    with pytest.raises(NeedsPasswordError) as exc_missing:
        convert_pdf_to_docx(enc_pdf, out_docx, ConversionOptions(), caps)
    assert exc_missing.value.encryption_kind == "pdf"

    with pytest.raises(NeedsPasswordError) as exc_wrong:
        convert_pdf_to_docx(enc_pdf, out_docx, ConversionOptions(password="badpass"), caps)
    assert exc_wrong.value.encryption_kind == "pdf"

    meta = convert_pdf_to_docx(enc_pdf, out_docx, ConversionOptions(password="pdfpass"), caps)
    assert out_docx.is_file() and meta["page_count"] == 1
    opened = Document(out_docx)
    assert "Confidential Board Minutes" in "\n".join(p.text for p in opened.paragraphs)

    # Direct unlock_pdf smoke test
    unlocked_pdf = tmp_path / "direct_unlocked.pdf"
    unlock_pdf(enc_pdf, unlocked_pdf, "pdfpass")
    assert unlocked_pdf.is_file()


def test_scanned_pdf_with_ocr_enabled_and_disabled(tmp_path: Path):
    scan_pdf = tmp_path / "scan.pdf"
    _make_scanned_pdf_with_text(scan_pdf, ["INVOICE TOTAL 4500 USD", "ACME OFFICE SUPPLIES"])

    caps = detect_capabilities(Settings())

    # OCR disabled -> embedded page images + explicit warning
    out_no_ocr = tmp_path / "scan_no_ocr.docx"
    meta_no_ocr = convert_pdf_to_docx(
        scan_pdf,
        out_no_ocr,
        ConversionOptions(ocr_enabled=False),
        caps,
    )
    assert out_no_ocr.is_file()
    assert any("ocr disabled" in w.lower() for w in meta_no_ocr["warnings"])
    doc_no_ocr = Document(out_no_ocr)
    assert len(doc_no_ocr.inline_shapes) >= 1

    # OCR enabled -> RapidOCR extracts editable text
    out_ocr = tmp_path / "scan_ocr.docx"
    meta_ocr = convert_pdf_to_docx(
        scan_pdf,
        out_ocr,
        ConversionOptions(ocr_enabled=True, ocr_language="eng"),
        caps,
    )
    assert meta_ocr["engine_used"] in {"rapidocr", "tesseract_eng"}
    assert out_ocr.is_file()
    doc_ocr = Document(out_ocr)
    text = "\n".join(p.text for p in doc_ocr.paragraphs).upper()
    assert "INVOICE" in text or "4500" in text


def test_bangla_ocr_without_tesseract_gives_clear_error():
    fake_caps = CapabilitiesResponse(
        runtime="local",
        storage_mode="local",
        max_file_mb=100,
        max_batch_mb=300,
        job_ttl_seconds=1200,
        engines=EngineCapabilities(),
        ocr=OcrCapabilities(rapidocr=True, tesseract_eng=False, tesseract_ben=False),
    )
    img = Image.new("RGB", (200, 100), color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    with pytest.raises(ConversionError) as exc:
        run_ocr_on_image(buf.getvalue(), "ben+eng", fake_caps)
    assert "bangla" in str(exc.value).lower() or "tesseract" in str(exc.value).lower()

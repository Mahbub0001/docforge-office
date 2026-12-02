import io
from pathlib import Path

import msoffcrypto
import openpyxl
import pymupdf
import pytest
from docx import Document
from pptx import Presentation

from app.config import Settings
from app.models.schemas import ConversionOptions
from app.services.capabilities import detect_capabilities
from app.services.converters.office_to_pdf import (
    NeedsPasswordError,
    build_libreoffice_command,
    convert_office_to_pdf,
)


def test_libreoffice_isolated_profile_flag_generation(tmp_path: Path):
    cmd1 = build_libreoffice_command(
        Path("/usr/bin/soffice"),
        tmp_path / "a.docx",
        tmp_path / "out1",
        tmp_path / "prof1",
    )
    cmd2 = build_libreoffice_command(
        Path("/usr/bin/soffice"),
        tmp_path / "b.docx",
        tmp_path / "out2",
        tmp_path / "prof2",
    )
    env_flags1 = [arg for arg in cmd1 if arg.startswith("-env:UserInstallation=file:///")]
    env_flags2 = [arg for arg in cmd2 if arg.startswith("-env:UserInstallation=file:///")]
    assert len(env_flags1) == 1
    assert len(env_flags2) == 1
    assert env_flags1[0] != env_flags2[0]
    assert "--headless" in cmd1 and "--norestore" in cmd1


def test_docx_to_pdf_preserves_bangla_and_headings(tmp_path: Path):
    settings = Settings()
    caps = detect_capabilities(settings)
    if not (caps.engines.word_com or caps.engines.libreoffice):
        pytest.skip("Neither Word COM nor LibreOffice installed in environment")

    doc = Document()
    doc.add_heading("Annual Financial Review 2026", level=1)
    doc.add_paragraph("বার্ষিক আর্থিক প্রতিবেদন ২০২৬ — Summary of Operations")
    in_path = tmp_path / "report.docx"
    out_path = tmp_path / "report.pdf"
    doc.save(in_path)

    meta = convert_office_to_pdf(
        input_path=in_path,
        output_path=out_path,
        source_format="docx",
        options=ConversionOptions(),
        capabilities=caps,
        settings=settings,
    )
    assert out_path.is_file() and out_path.stat().st_size > 0
    assert meta["page_count"] >= 1
    with pymupdf.open(out_path) as pdf:
        assert len(pdf) >= 1
        text = "".join(p.get_text("text") for p in pdf)
        assert "Annual Financial Review" in text


def test_pptx_to_pdf_converts_slides(tmp_path: Path):
    settings = Settings()
    caps = detect_capabilities(settings)
    if not (caps.engines.ppt_com or caps.engines.libreoffice):
        pytest.skip("Neither PowerPoint COM nor LibreOffice installed in environment")

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Q4 Executive Deck"
    slide.placeholders[1].text = "Key milestone reached"
    in_path = tmp_path / "deck.pptx"
    out_path = tmp_path / "deck.pdf"
    prs.save(in_path)

    meta = convert_office_to_pdf(
        input_path=in_path,
        output_path=out_path,
        source_format="pptx",
        options=ConversionOptions(),
        capabilities=caps,
        settings=settings,
    )
    assert out_path.is_file()
    assert meta["page_count"] == 1


def test_xlsx_to_pdf_wide_sheet_auto_landscape(tmp_path: Path):
    settings = Settings()
    caps = detect_capabilities(settings)
    if not (caps.engines.excel_com or caps.engines.libreoffice):
        pytest.skip("Neither Excel COM nor LibreOffice installed in environment")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "WideMetrics"
    ws.append([f"Col{i}" for i in range(1, 10)])
    ws.append([i * 100 for i in range(1, 10)])
    in_path = tmp_path / "wide.xlsx"
    out_path = tmp_path / "wide.pdf"
    wb.save(in_path)

    meta = convert_office_to_pdf(
        input_path=in_path,
        output_path=out_path,
        source_format="xlsx",
        options=ConversionOptions(fit_to_page_width=True, orientation="auto"),
        capabilities=caps,
        settings=settings,
    )
    assert out_path.is_file()
    assert meta["page_count"] >= 1
    with pymupdf.open(out_path) as pdf:
        rect = pdf[0].rect
        assert rect.width > rect.height


def test_encrypted_ooxml_requires_password_and_unlocks(tmp_path: Path):
    settings = Settings()
    caps = detect_capabilities(settings)
    if not (caps.engines.word_com or caps.engines.libreoffice):
        pytest.skip("Neither Word COM nor LibreOffice installed in environment")

    doc = Document()
    doc.add_heading("Confidential Memo", level=1)
    doc.add_paragraph("Unlocked payload verified.")
    plain_buf = io.BytesIO()
    doc.save(plain_buf)
    plain_buf.seek(0)

    enc_path = tmp_path / "locked.docx"
    with open(enc_path, "wb") as f:
        msoffcrypto.OfficeFile(plain_buf).encrypt("office123", f)

    out_path = tmp_path / "locked.pdf"
    with pytest.raises(NeedsPasswordError) as exc_missing:
        convert_office_to_pdf(
            input_path=enc_path,
            output_path=out_path,
            source_format="docx",
            options=ConversionOptions(),
            capabilities=caps,
            settings=settings,
        )
    assert exc_missing.value.encryption_kind == "ooxml"

    with pytest.raises(NeedsPasswordError) as exc_wrong:
        convert_office_to_pdf(
            input_path=enc_path,
            output_path=out_path,
            source_format="docx",
            options=ConversionOptions(password="wrongpass"),
            capabilities=caps,
            settings=settings,
        )
    assert exc_wrong.value.encryption_kind == "ooxml"

    meta = convert_office_to_pdf(
        input_path=enc_path,
        output_path=out_path,
        source_format="docx",
        options=ConversionOptions(password="office123"),
        capabilities=caps,
        settings=settings,
    )
    assert out_path.is_file() and meta["page_count"] >= 1
    with pymupdf.open(out_path) as pdf:
        text = "".join(p.get_text("text") for p in pdf)
        assert "Unlocked payload verified" in text

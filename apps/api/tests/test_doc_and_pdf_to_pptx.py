import io
from pathlib import Path

import pymupdf
from docx import Document
from docx.shared import Inches
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from app.config import Settings
from app.models.schemas import ConversionOptions
from app.services.capabilities import detect_capabilities
from app.services.converters.doc_to_pptx import convert_docx_to_pptx
from app.services.converters.pdf_to_pptx import convert_pdf_to_pptx


def _make_png_bytes(width: int = 300, height: int = 200) -> bytes:
    img = Image.new("RGB", (width, height), color=(29, 78, 216))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, width - 20, height - 20], outline=(255, 255, 255), width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_docx_to_pptx_smart_editable_overflow_and_tables(tmp_path: Path):
    doc = Document()
    doc.add_heading("Annual Strategy Deck", level=1)
    doc.add_paragraph("Prepared for Executive Committee — বাংলা ইউনিকোড সমর্থন")

    doc.add_heading("Detailed Market Narrative", level=2)
    # 1,200-word unheaded body section to force automatic "(cont.)" pagination
    para_words = " ".join(f"strategy_metric_{i}" for i in range(1, 201))
    for _ in range(6):
        doc.add_paragraph(para_words)

    doc.add_heading("Regional Performance Table", level=2)
    table = doc.add_table(rows=26, cols=4)
    headers = ["Region", "Q1 Revenue", "Q2 Revenue", "Growth"]
    for c_idx, h in enumerate(headers):
        table.cell(0, c_idx).text = h
    for r_idx in range(1, 26):
        table.cell(r_idx, 0).text = f"Division {r_idx}"
        table.cell(r_idx, 1).text = f"${r_idx * 10}k"
        table.cell(r_idx, 2).text = f"${r_idx * 12}k"
        table.cell(r_idx, 3).text = "+20%"

    doc.add_heading("Architecture Diagram", level=2)
    doc.add_paragraph("Key platform diagram showing regional nodes and latency targets.")
    img_path = tmp_path / "figure.png"
    img_path.write_bytes(_make_png_bytes(300, 200))
    doc.add_picture(str(img_path), width=Inches(3.0))

    in_docx = tmp_path / "complex.docx"
    out_pptx = tmp_path / "complex.pptx"
    doc.save(in_docx)

    settings = Settings()
    caps = detect_capabilities(settings)
    meta = convert_docx_to_pptx(
        in_docx,
        out_pptx,
        ConversionOptions(
            slide_mode="smart_editable",
            theme="executive_navy",
            aspect_ratio="16:9",
            max_bullets_per_slide=6,
        ),
        caps,
        settings,
    )

    assert out_pptx.is_file()
    prs = Presentation(out_pptx)
    # 16:9 dimensions: 13.333 x 7.5 in
    assert abs(prs.slide_width.inches - 13.333) < 0.05
    assert abs(prs.slide_height.inches - 7.5) < 0.05
    assert meta["slide_count"] == len(prs.slides)
    assert len(prs.slides) >= 6

    titles = []
    table_slides = []
    picture_count = 0
    for slide in prs.slides:
        slide_texts = [
            shape.text.strip()
            for shape in slide.shapes
            if shape.has_text_frame and shape.text.strip()
        ]
        if slide_texts:
            titles.append(slide_texts[0])
        for shape in slide.shapes:
            if shape.has_table:
                tbl = shape.table
                table_slides.append(tbl)
                # 1 header + up to 8 data rows = max 9 rows per slide
                assert len(tbl.rows) <= 9
                # Every split table slide repeats the header row!
                assert [tbl.cell(0, c).text for c in range(4)] == headers
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                picture_count += 1

    assert any("(cont.)" in t for t in titles)
    # 25 data rows at 8 rows/slide -> 4 split table slides (8 + 8 + 8 + 1)
    assert len(table_slides) == 4
    assert picture_count >= 1


def test_docx_to_pptx_exact_visual_mode(tmp_path: Path):
    doc = Document()
    doc.add_heading("Visual Parity Check", level=1)
    doc.add_paragraph("Exact layout rendering test.")
    in_docx = tmp_path / "visual.docx"
    out_pptx = tmp_path / "visual.pptx"
    doc.save(in_docx)

    settings = Settings()
    caps = detect_capabilities(settings)
    meta = convert_docx_to_pptx(
        in_docx,
        out_pptx,
        ConversionOptions(slide_mode="exact_visual", aspect_ratio="16:9"),
        caps,
        settings,
    )
    assert out_pptx.is_file()
    prs = Presentation(out_pptx)
    assert meta["mode"] == "exact_visual"
    assert len(prs.slides) >= 1
    assert any(sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in prs.slides[0].shapes)


def test_pdf_to_pptx_native_and_scanned_ocr(tmp_path: Path):
    # Native multi-block PDF
    native_pdf = tmp_path / "native.pdf"
    ndoc = pymupdf.open()
    npage = ndoc.new_page()
    npage.insert_text((72, 72), "Quarterly Sales Deck", fontsize=22)
    npage.insert_text((72, 130), "Total units shipped increased by 34% YoY.", fontsize=12)
    ndoc.save(native_pdf)
    ndoc.close()

    caps = detect_capabilities(Settings())
    native_pptx = tmp_path / "native.pptx"
    meta_native = convert_pdf_to_pptx(
        native_pdf,
        native_pptx,
        ConversionOptions(slide_mode="smart_editable"),
        caps,
    )
    assert meta_native["slide_count"] == 1
    prs_native = Presentation(native_pptx)
    all_text = "\n".join(
        sh.text for sh in prs_native.slides[0].shapes if sh.has_text_frame
    )
    assert "Quarterly Sales Deck" in all_text
    assert "34%" in all_text

    # Scanned image PDF
    img = Image.new("RGB", (1200, 600), color="white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except OSError:
        font = ImageFont.load_default(size=42)
    draw.text((80, 120), "BUDGET REPORT 2026", fill="black", font=font)
    draw.text((80, 240), "OPERATING MARGIN 18 PERCENT", fill="black", font=font)
    ibuf = io.BytesIO()
    img.save(ibuf, format="PNG")

    scan_pdf = tmp_path / "scan.pdf"
    sdoc = pymupdf.open()
    spage = sdoc.new_page(width=600, height=300)
    spage.insert_image(spage.rect, stream=ibuf.getvalue())
    sdoc.save(scan_pdf)
    sdoc.close()

    # With OCR enabled
    scan_ocr_pptx = tmp_path / "scan_ocr.pptx"
    convert_pdf_to_pptx(
        scan_pdf,
        scan_ocr_pptx,
        ConversionOptions(slide_mode="smart_editable", ocr_enabled=True, ocr_language="eng"),
        caps,
    )
    prs_scan_ocr = Presentation(scan_ocr_pptx)
    ocr_texts = "\n".join(
        sh.text for sh in prs_scan_ocr.slides[0].shapes if sh.has_text_frame
    ).upper()
    assert "BUDGET" in ocr_texts or "REPORT" in ocr_texts or "MARGIN" in ocr_texts

    # With OCR disabled -> clean visual slide + warning
    scan_no_ocr_pptx = tmp_path / "scan_no_ocr.pptx"
    meta_no_ocr = convert_pdf_to_pptx(
        scan_pdf,
        scan_no_ocr_pptx,
        ConversionOptions(slide_mode="smart_editable", ocr_enabled=False),
        caps,
    )
    assert any("ocr disabled" in w.lower() for w in meta_no_ocr["warnings"])
    prs_no_ocr = Presentation(scan_no_ocr_pptx)
    assert any(sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in prs_no_ocr.slides[0].shapes)


def test_pdf_to_pptx_graphic_slide_preserves_background_and_editable_text(tmp_path: Path):
    slide_pdf = tmp_path / "graphic_slide.pdf"
    doc = pymupdf.open()
    p = doc.new_page(width=960, height=540)
    p.draw_rect(p.rect, color=None, fill=(0.11, 0.25, 0.21))
    p.draw_circle((780, 220), 28, color=None, fill=(0.80, 0.54, 0.14))
    p.insert_text((72, 200), "Survey Research Deck", fontsize=36, fontname="tiro", color=(1, 1, 1))
    doc.save(slide_pdf)
    doc.close()

    caps = detect_capabilities(Settings())
    out_pptx = tmp_path / "graphic_slide.pptx"
    convert_pdf_to_pptx(
        slide_pdf,
        out_pptx,
        ConversionOptions(slide_mode="smart_editable", aspect_ratio="16:9"),
        caps,
    )
    prs = Presentation(out_pptx)
    assert len(prs.slides) == 1
    assert any(sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in prs.slides[0].shapes)
    texts = "\n".join(sh.text for sh in prs.slides[0].shapes if sh.has_text_frame)
    assert "Survey Research Deck" in texts

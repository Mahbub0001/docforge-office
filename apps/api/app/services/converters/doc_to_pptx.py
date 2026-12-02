from __future__ import annotations

import io
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf
from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from app.config import Settings
from app.models.schemas import CapabilitiesResponse, ConversionOptions
from app.services.converters.office_to_pdf import (
    convert_office_to_pdf,
    prepare_office_input,
)
from app.services.text_utils import sanitize_xml_text


@dataclass(frozen=True, slots=True)
class SlideTheme:
    name: str
    bg: RGBColor
    hero_bg: RGBColor
    hero_text: RGBColor
    title_ink: RGBColor
    body_ink: RGBColor
    muted_ink: RGBColor
    accent: RGBColor
    table_header_bg: RGBColor
    table_header_ink: RGBColor
    table_row_even: RGBColor
    table_row_odd: RGBColor


THEMES: dict[str, SlideTheme] = {
    "corporate_slate": SlideTheme(
        name="corporate_slate",
        bg=RGBColor(0xF8, 0xFA, 0xFC),
        hero_bg=RGBColor(0x0F, 0x17, 0x2A),
        hero_text=RGBColor(0xF8, 0xFA, 0xFC),
        title_ink=RGBColor(0x0F, 0x17, 0x2A),
        body_ink=RGBColor(0x1E, 0x29, 0x3B),
        muted_ink=RGBColor(0x47, 0x55, 0x69),
        accent=RGBColor(0x1D, 0x4E, 0xD8),
        table_header_bg=RGBColor(0x1E, 0x29, 0x3B),
        table_header_ink=RGBColor(0xFF, 0xFF, 0xFF),
        table_row_even=RGBColor(0xFF, 0xFF, 0xFF),
        table_row_odd=RGBColor(0xEE, 0xF2, 0xF6),
    ),
    "executive_navy": SlideTheme(
        name="executive_navy",
        bg=RGBColor(0xFF, 0xFF, 0xFF),
        hero_bg=RGBColor(0x1E, 0x3A, 0x5F),
        hero_text=RGBColor(0xFF, 0xFF, 0xFF),
        title_ink=RGBColor(0x1E, 0x3A, 0x5F),
        body_ink=RGBColor(0x0F, 0x17, 0x2A),
        muted_ink=RGBColor(0x47, 0x55, 0x69),
        accent=RGBColor(0x25, 0x63, 0xEB),
        table_header_bg=RGBColor(0x1E, 0x3A, 0x5F),
        table_header_ink=RGBColor(0xFF, 0xFF, 0xFF),
        table_row_even=RGBColor(0xFF, 0xFF, 0xFF),
        table_row_odd=RGBColor(0xF1, 0xF5, 0xF9),
    ),
    "minimal_daylight": SlideTheme(
        name="minimal_daylight",
        bg=RGBColor(0xFA, 0xFA, 0xF9),
        hero_bg=RGBColor(0x18, 0x18, 0x1B),
        hero_text=RGBColor(0xFA, 0xFA, 0xF9),
        title_ink=RGBColor(0x18, 0x18, 0x1B),
        body_ink=RGBColor(0x27, 0x27, 0x2A),
        muted_ink=RGBColor(0x52, 0x52, 0x5B),
        accent=RGBColor(0x02, 0x84, 0xC7),
        table_header_bg=RGBColor(0x27, 0x27, 0x2A),
        table_header_ink=RGBColor(0xFF, 0xFF, 0xFF),
        table_row_even=RGBColor(0xFF, 0xFF, 0xFF),
        table_row_odd=RGBColor(0xF4, 0xF4, 0xF5),
    ),
}


def get_theme(name: str) -> SlideTheme:
    return THEMES.get(name, THEMES["corporate_slate"])


def create_presentation(aspect_ratio: str) -> tuple[Presentation, float, float]:
    prs = Presentation()
    if aspect_ratio == "4:3":
        width_in, height_in = 10.0, 7.5
    else:
        width_in, height_in = 13.333, 7.5
    prs.slide_width = Inches(width_in)
    prs.slide_height = Inches(height_in)
    return prs, width_in, height_in


def apply_slide_background(slide, color: RGBColor) -> None:
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color


def add_slide_chrome(
    slide,
    title: str,
    theme: SlideTheme,
    width_in: float,
    height_in: float,
    slide_num: int,
) -> None:
    apply_slide_background(slide, theme.bg)

    # Top title box
    title_box = slide.shapes.add_textbox(
        Inches(0.6),
        Inches(0.35),
        Inches(width_in - 1.2),
        Inches(0.72),
    )
    tf = title_box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.text = sanitize_xml_text(title)
    p.font.size = Pt(24)
    p.font.bold = True
    p.font.color.rgb = theme.title_ink

    # Accent hairline rule
    rule = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Inches(0.6),
        Inches(1.12),
        Inches(width_in - 1.2),
        Inches(0.03),
    )
    rule.fill.solid()
    rule.fill.fore_color.rgb = theme.accent
    rule.line.fill.background()

    # Subtle slide number footer
    footer_box = slide.shapes.add_textbox(
        Inches(width_in - 1.4),
        Inches(height_in - 0.42),
        Inches(0.8),
        Inches(0.28),
    )
    ftf = footer_box.text_frame
    fp = ftf.paragraphs[0]
    fp.text = str(slide_num)
    fp.alignment = PP_ALIGN.RIGHT
    fp.font.size = Pt(10)
    fp.font.color.rgb = theme.muted_ink


def add_full_bleed_image_slide(
    prs: Presentation,
    image_bytes: bytes,
    width_in: float,
    height_in: float,
) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    with Image.open(io.BytesIO(image_bytes)) as img:
        iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return
    slide_aspect = width_in / height_in
    img_aspect = iw / ih
    if img_aspect >= slide_aspect:
        pic_w = width_in
        pic_h = width_in / img_aspect
    else:
        pic_h = height_in
        pic_w = height_in * img_aspect
    left = (width_in - pic_w) / 2.0
    top = (height_in - pic_h) / 2.0
    slide.shapes.add_picture(
        io.BytesIO(image_bytes),
        Inches(left),
        Inches(top),
        width=Inches(pic_w),
        height=Inches(pic_h),
    )


@dataclass(slots=True)
class _TextItem:
    text: str
    kind: str  # "bullet" | "subheading" | "body"


def _extract_paragraph_images(paragraph: Paragraph, doc: Document) -> list[bytes]:
    images: list[bytes] = []
    blips = paragraph._element.findall(".//" + qn("a:blip"))
    for blip in blips:
        r_id = blip.get(qn("r:embed"))
        if not r_id:
            continue
        part = doc.part.related_parts.get(r_id)
        if part is None:
            continue
        raw = part.blob
        try:
            with Image.open(io.BytesIO(raw)) as img:
                fmt = (img.format or "").upper()
                if fmt in {"PNG", "JPEG"}:
                    images.append(raw)
                else:
                    out = io.BytesIO()
                    img.convert("RGBA").save(out, format="PNG")
                    images.append(out.getvalue())
        except Exception:
            continue
    return images


def _is_list_paragraph(paragraph: Paragraph) -> bool:
    style_name = (paragraph.style.name or "").lower() if paragraph.style else ""
    if "list" in style_name or "bullet" in style_name:
        return True
    p_pr = paragraph._element.pPr
    if p_pr is not None and p_pr.find(qn("w:numPr")) is not None:
        return True
    return False


def _heading_level(paragraph: Paragraph) -> int | None:
    style_name = (paragraph.style.name or "").strip().lower() if paragraph.style else ""
    if style_name == "title":
        return 1
    if style_name.startswith("heading"):
        for token in style_name.split():
            if token.isdigit():
                return int(token)
        return 1
    p_pr = paragraph._element.pPr
    if p_pr is not None:
        outline = p_pr.find(qn("w:outlineLvl"))
        if outline is not None:
            val = outline.get(qn("w:val"))
            if val is not None and val.isdigit():
                return int(val) + 1
    return None


def _split_long_text(text: str, max_chars: int = 340) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    words = text.split()
    chunks: list[str] = []
    current: list[str] = []
    cur_len = 0
    for word in words:
        add_len = len(word) + (1 if current else 0)
        if current and cur_len + add_len > max_chars:
            chunks.append(" ".join(current))
            current = [word]
            cur_len = len(word)
        else:
            current.append(word)
            cur_len += add_len
    if current:
        chunks.append(" ".join(current))
    return chunks


def _estimate_item_height_in(item: _TextItem, frame_width_in: float) -> float:
    chars_per_line = max(24, int(frame_width_in * 8.2))
    lines = max(1, math.ceil(len(item.text) / chars_per_line))
    line_h = 0.34 if item.kind == "subheading" else 0.30
    gap = 0.16 if item.kind == "subheading" else 0.14
    return lines * line_h + gap


def _render_text_items_box(
    slide,
    items: list[_TextItem],
    theme: SlideTheme,
    left_in: float,
    top_in: float,
    width_in: float,
    height_in: float,
) -> None:
    box = slide.shapes.add_textbox(
        Inches(left_in),
        Inches(top_in),
        Inches(width_in),
        Inches(height_in),
    )
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0

    for idx, item in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(8)
        if item.kind == "subheading":
            p.text = item.text
            p.font.size = Pt(18)
            p.font.bold = True
            p.font.color.rgb = theme.title_ink
        elif item.kind == "bullet":
            p.text = f"•  {item.text}"
            p.font.size = Pt(15)
            p.font.color.rgb = theme.body_ink
        else:
            p.text = item.text
            p.font.size = Pt(15)
            p.font.color.rgb = theme.body_ink


def _add_fitted_picture(
    slide,
    image_bytes: bytes,
    box_left: float,
    box_top: float,
    box_w: float,
    box_h: float,
) -> None:
    with Image.open(io.BytesIO(image_bytes)) as img:
        iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return
    scale = min(box_w / iw, box_h / ih)
    pic_w = iw * scale
    pic_h = ih * scale
    left = box_left + (box_w - pic_w) / 2.0
    top = box_top + (box_h - pic_h) / 2.0
    slide.shapes.add_picture(
        io.BytesIO(image_bytes),
        Inches(left),
        Inches(top),
        width=Inches(pic_w),
        height=Inches(pic_h),
    )


def convert_docx_to_pptx(
    input_path: Path,
    output_path: Path,
    options: ConversionOptions,
    capabilities: CapabilitiesResponse,
    settings: Settings,
) -> dict[str, Any]:
    """Convert DOCX to PPTX in either smart_editable (auto-paginated) or exact_visual mode."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []

    with tempfile.TemporaryDirectory(prefix="docforge_doc2pptx_") as tmp:
        tmp_dir = Path(tmp)
        prepared = prepare_office_input(
            input_path=input_path,
            work_dir=tmp_dir,
            source_format="docx",
            password=options.password,
        )

        if options.slide_mode == "exact_visual":
            temp_pdf = tmp_dir / "visual.pdf"
            convert_office_to_pdf(
                input_path=prepared,
                output_path=temp_pdf,
                source_format="docx",
                options=options,
                capabilities=capabilities,
                settings=settings,
            )
            prs, width_in, height_in = create_presentation(options.aspect_ratio)
            outline: list[dict[str, Any]] = []
            zoom = 200 / 72.0
            matrix = pymupdf.Matrix(zoom, zoom)
            with pymupdf.open(temp_pdf) as pdf:
                for idx, page in enumerate(pdf):
                    pix = page.get_pixmap(matrix=matrix)
                    add_full_bleed_image_slide(prs, pix.tobytes("png"), width_in, height_in)
                    outline.append(
                        {
                            "index": idx + 1,
                            "title": f"Page {idx + 1}",
                            "bullets": [],
                            "has_table": False,
                            "has_image": True,
                        }
                    )
            prs.save(output_path)
            return {
                "slide_count": len(prs.slides),
                "mode": "exact_visual",
                "warnings": warnings,
                "outline_summary": outline,
                "size_bytes": output_path.stat().st_size,
            }

        doc = Document(prepared)
        theme = get_theme(options.theme)
        prs, width_in, height_in = create_presentation(options.aspect_ratio)
        outline_summary: list[dict[str, Any]] = []

        blank_layout = prs.slide_layouts[6]
        current_title = Path(input_path.name).stem.replace("_", " ").strip() or "Overview"
        section_slide_count = 0
        pending_items: list[_TextItem] = []

        body_top_in = 1.32
        body_height_in = height_in - body_top_in - 0.55
        full_width_in = width_in - 1.2

        def _next_section_title() -> str:
            nonlocal section_slide_count
            title = current_title if section_slide_count == 0 else f"{current_title} (cont.)"
            section_slide_count += 1
            return title

        def _flush_text_slides(trailing_image: bytes | None = None) -> None:
            nonlocal pending_items
            if not pending_items and trailing_image is None:
                return

            if not pending_items and trailing_image is not None:
                slide = prs.slides.add_slide(blank_layout)
                title = _next_section_title()
                add_slide_chrome(slide, title, theme, width_in, height_in, len(prs.slides))
                _add_fitted_picture(
                    slide,
                    trailing_image,
                    0.8,
                    body_top_in + 0.1,
                    width_in - 1.6,
                    body_height_in - 0.2,
                )
                outline_summary.append(
                    {
                        "index": len(prs.slides),
                        "title": title,
                        "bullets": [],
                        "has_table": False,
                        "has_image": True,
                    }
                )
                return

            chunks: list[list[_TextItem]] = []
            cur_chunk: list[_TextItem] = []
            cur_h = 0.0
            for item in pending_items:
                item_w = full_width_in
                est_h = _estimate_item_height_in(item, item_w)
                if cur_chunk and (
                    len(cur_chunk) >= options.max_bullets_per_slide
                    or cur_h + est_h > body_height_in
                ):
                    chunks.append(cur_chunk)
                    cur_chunk = [item]
                    cur_h = est_h
                else:
                    cur_chunk.append(item)
                    cur_h += est_h
            if cur_chunk:
                chunks.append(cur_chunk)

            for idx, chunk in enumerate(chunks):
                is_last_with_img = idx == len(chunks) - 1 and trailing_image is not None
                slide = prs.slides.add_slide(blank_layout)
                title = _next_section_title()
                add_slide_chrome(slide, title, theme, width_in, height_in, len(prs.slides))
                if is_last_with_img:
                    left_col_w = full_width_in * 0.54
                    right_col_x = 0.6 + left_col_w + 0.35
                    right_col_w = width_in - 0.6 - right_col_x
                    _render_text_items_box(
                        slide,
                        chunk,
                        theme,
                        0.6,
                        body_top_in,
                        left_col_w,
                        body_height_in,
                    )
                    _add_fitted_picture(
                        slide,
                        trailing_image,
                        right_col_x,
                        body_top_in + 0.1,
                        right_col_w,
                        body_height_in - 0.2,
                    )
                else:
                    _render_text_items_box(
                        slide,
                        chunk,
                        theme,
                        0.6,
                        body_top_in,
                        full_width_in,
                        body_height_in,
                    )
                outline_summary.append(
                    {
                        "index": len(prs.slides),
                        "title": title,
                        "bullets": [it.text[:100] for it in chunk[:5]],
                        "has_table": False,
                        "has_image": is_last_with_img,
                    }
                )
            pending_items = []

        def _emit_hero_slide(title_text: str, subtitle_lines: list[str]) -> None:
            slide = prs.slides.add_slide(blank_layout)
            apply_slide_background(slide, theme.hero_bg)
            accent_bar = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE,
                Inches(0.8),
                Inches(2.3),
                Inches(1.1),
                Inches(0.08),
            )
            accent_bar.fill.solid()
            accent_bar.fill.fore_color.rgb = theme.accent
            accent_bar.line.fill.background()

            tbox = slide.shapes.add_textbox(
                Inches(0.8),
                Inches(2.55),
                Inches(width_in - 1.6),
                Inches(1.6),
            )
            ttf = tbox.text_frame
            ttf.word_wrap = True
            tp = ttf.paragraphs[0]
            tp.text = sanitize_xml_text(title_text)
            tp.font.size = Pt(36)
            tp.font.bold = True
            tp.font.color.rgb = theme.hero_text

            if subtitle_lines:
                sbox = slide.shapes.add_textbox(
                    Inches(0.8),
                    Inches(4.25),
                    Inches(width_in - 1.6),
                    Inches(1.4),
                )
                stf = sbox.text_frame
                stf.word_wrap = True
                for i, line in enumerate(subtitle_lines[:3]):
                    sp = stf.paragraphs[0] if i == 0 else stf.add_paragraph()
                    sp.text = sanitize_xml_text(line)
                    sp.font.size = Pt(18)
                    sp.font.color.rgb = theme.hero_text

            outline_summary.append(
                {
                    "index": len(prs.slides),
                    "title": sanitize_xml_text(title_text),
                    "bullets": [sanitize_xml_text(s)[:100] for s in subtitle_lines[:3]],
                    "has_table": False,
                    "has_image": False,
                }
            )

        def _emit_table_slides(table: Table) -> None:
            rows_data: list[list[str]] = []
            for row in table.rows:
                rows_data.append(
                    [sanitize_xml_text(cell.text).strip().replace("\n", " ") for cell in row.cells]
                )
            if not rows_data:
                return
            num_cols = max(len(r) for r in rows_data)
            if num_cols == 0:
                return
            header = rows_data[0]
            body_rows = rows_data[1:]
            max_data_rows = 8
            chunks = (
                [body_rows[i : i + max_data_rows] for i in range(0, len(body_rows), max_data_rows)]
                if body_rows
                else [[]]
            )

            for chunk_rows in chunks:
                slide = prs.slides.add_slide(blank_layout)
                title = _next_section_title()
                add_slide_chrome(slide, title, theme, width_in, height_in, len(prs.slides))
                display_rows = [header] + chunk_rows
                n_rows = len(display_rows)
                row_h = min(0.56, (body_height_in - 0.15) / max(1, n_rows))
                tbl_shape = slide.shapes.add_table(
                    n_rows,
                    num_cols,
                    Inches(0.6),
                    Inches(body_top_in),
                    Inches(full_width_in),
                    Inches(row_h * n_rows),
                )
                ppt_table = tbl_shape.table
                col_w = Inches(full_width_in / num_cols)
                for c in range(num_cols):
                    ppt_table.columns[c].width = col_w

                for r_idx, row_vals in enumerate(display_rows):
                    is_header = r_idx == 0
                    bg_color = (
                        theme.table_header_bg
                        if is_header
                        else (theme.table_row_even if r_idx % 2 == 1 else theme.table_row_odd)
                    )
                    fg_color = theme.table_header_ink if is_header else theme.body_ink
                    for c_idx in range(num_cols):
                        cell = ppt_table.cell(r_idx, c_idx)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = bg_color
                        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                        val = row_vals[c_idx] if c_idx < len(row_vals) else ""
                        cell.text = val
                        for p in cell.text_frame.paragraphs:
                            p.font.size = Pt(12 if is_header else 11)
                            p.font.bold = is_header
                            p.font.color.rgb = fg_color

                outline_summary.append(
                    {
                        "index": len(prs.slides),
                        "title": title,
                        "bullets": [" | ".join(header[:4])],
                        "has_table": True,
                        "has_image": False,
                    }
                )

        body_children = list(doc.element.body)
        i = 0
        while i < len(body_children):
            el = body_children[i]
            tag = el.tag.split("}")[-1]
            if tag == "p":
                para = Paragraph(el, doc)
                lvl = _heading_level(para)
                text = sanitize_xml_text(para.text).strip()
                imgs = _extract_paragraph_images(para, doc)

                if lvl == 1 and text:
                    _flush_text_slides()
                    # Collect immediate short intro paragraphs (non-heading, non-image) as hero subtitle
                    subtitles: list[str] = []
                    j = i + 1
                    while j < len(body_children) and len(subtitles) < 2:
                        nxt = body_children[j]
                        if nxt.tag.split("}")[-1] != "p":
                            break
                        nxt_p = Paragraph(nxt, doc)
                        if _heading_level(nxt_p) is not None or _extract_paragraph_images(nxt_p, doc):
                            break
                        nxt_txt = sanitize_xml_text(nxt_p.text).strip()
                        if nxt_txt and len(nxt_txt) <= 140:
                            subtitles.append(nxt_txt)
                            j += 1
                        else:
                            break
                    _emit_hero_slide(text, subtitles)
                    current_title = text
                    section_slide_count = 0
                    i = j
                    continue

                if lvl == 2 and text:
                    _flush_text_slides()
                    current_title = text
                    section_slide_count = 0
                    i += 1
                    continue

                if lvl is not None and lvl >= 3 and text:
                    pending_items.append(_TextItem(text=text, kind="subheading"))
                elif text:
                    kind = "bullet" if _is_list_paragraph(para) else "body"
                    for chunk_txt in _split_long_text(text):
                        pending_items.append(_TextItem(text=chunk_txt, kind=kind))

                if imgs:
                    _flush_text_slides(trailing_image=imgs[0])
                    for extra_img in imgs[1:]:
                        _flush_text_slides(trailing_image=extra_img)

            elif tag == "tbl":
                _flush_text_slides()
                _emit_table_slides(Table(el, doc))

            i += 1

        _flush_text_slides()

        if len(prs.slides) == 0:
            _emit_hero_slide(current_title, ["Empty document"])

        prs.save(output_path)

    return {
        "slide_count": len(prs.slides),
        "mode": "smart_editable",
        "warnings": warnings,
        "outline_summary": outline_summary,
        "size_bytes": output_path.stat().st_size,
    }

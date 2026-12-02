from __future__ import annotations

import io
import tempfile
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

from app.models.schemas import CapabilitiesResponse, ConversionOptions
from app.services.converters.doc_to_pptx import (
    add_full_bleed_image_slide,
    add_slide_chrome,
    apply_slide_background,
    create_presentation,
    get_theme,
)
from app.services.converters.pdf_layout_utils import (
    extract_logical_text_groups,
    render_text_stripped_background,
    rgb_int_to_tuple,
    should_use_exact_layout,
)
from app.services.converters.pdf_to_docx import unlock_pdf
from app.services.exceptions import ConversionError
from app.services.ocr_service import OcrLine, run_ocr_on_image
from app.services.text_utils import parse_page_ranges, sanitize_xml_text


def _page_is_scanned(page: pymupdf.Page) -> bool:
    non_ws = len("".join(page.get_text("text").split()))
    return non_ws < 20 and len(page.get_images(full=False)) > 0


def _cluster_ocr_lines(lines: list[OcrLine], gap_px: float = 28.0) -> list[list[OcrLine]]:
    """Group vertically adjacent OCR lines into cohesive paragraph blocks."""
    if not lines:
        return []
    ordered = sorted(lines, key=lambda ln: (ln.bbox[1], ln.bbox[0]))
    clusters: list[list[OcrLine]] = [[ordered[0]]]
    for line in ordered[1:]:
        prev = clusters[-1][-1]
        prev_h = max(12.0, prev.bbox[3] - prev.bbox[1])
        vertical_gap = line.bbox[1] - prev.bbox[3]
        if vertical_gap <= max(gap_px, prev_h * 0.9):
            clusters[-1].append(line)
        else:
            clusters.append([line])
    return clusters


def convert_pdf_to_pptx(
    input_path: Path,
    output_path: Path,
    options: ConversionOptions,
    capabilities: CapabilitiesResponse,
) -> dict[str, Any]:
    """Convert PDF to PPTX in smart_editable (native blocks / OCR boxes) or exact_visual mode."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []
    outline_summary: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="docforge_pdf2pptx_") as tmp:
        tmp_dir = Path(tmp)
        unlocked_pdf = unlock_pdf(input_path, tmp_dir / "unlocked.pdf", options.password)

        with pymupdf.open(unlocked_pdf) as src_doc:
            total_pages = len(src_doc)
            if total_pages == 0:
                raise ConversionError("PDF contains 0 pages.")
            page_indices = (
                [p - 1 for p in parse_page_ranges(options.page_range, total_pages)]
                if options.page_range
                else list(range(total_pages))
            )

            prs, width_in, height_in = create_presentation(options.aspect_ratio)
            theme = get_theme(options.theme)
            blank_layout = prs.slide_layouts[6]

            if options.slide_mode == "exact_visual":
                zoom = 200 / 72.0
                matrix = pymupdf.Matrix(zoom, zoom)
                for slide_idx, page_idx in enumerate(page_indices, start=1):
                    pix = src_doc[page_idx].get_pixmap(matrix=matrix)
                    add_full_bleed_image_slide(prs, pix.tobytes("png"), width_in, height_in)
                    outline_summary.append(
                        {
                            "index": slide_idx,
                            "title": f"Page {page_idx + 1}",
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
                    "outline_summary": outline_summary,
                    "size_bytes": output_path.stat().st_size,
                }

            # smart_editable mode
            ocr_zoom = 250 / 72.0
            ocr_matrix = pymupdf.Matrix(ocr_zoom, ocr_zoom)
            visual_zoom = 180 / 72.0
            visual_matrix = pymupdf.Matrix(visual_zoom, visual_zoom)
            ocr_disabled_warned = False

            for slide_idx, page_idx in enumerate(page_indices, start=1):
                page = src_doc[page_idx]
                page_w = max(1.0, float(page.rect.width))
                page_h = max(1.0, float(page.rect.height))

                if _page_is_scanned(page):
                    if not options.ocr_enabled:
                        if not ocr_disabled_warned:
                            warnings.append("Scanned PDF pages converted as images (OCR disabled).")
                            ocr_disabled_warned = True
                        pix = page.get_pixmap(matrix=visual_matrix)
                        add_full_bleed_image_slide(prs, pix.tobytes("png"), width_in, height_in)
                        outline_summary.append(
                            {
                                "index": slide_idx,
                                "title": f"Scanned Page {page_idx + 1}",
                                "bullets": [],
                                "has_table": False,
                                "has_image": True,
                            }
                        )
                        continue

                    pix = page.get_pixmap(matrix=ocr_matrix)
                    img_w = max(1.0, float(pix.width))
                    img_h = max(1.0, float(pix.height))
                    ocr_res = run_ocr_on_image(
                        pix.tobytes("png"),
                        options.ocr_language,
                        capabilities,
                    )
                    slide = prs.slides.add_slide(blank_layout)
                    apply_slide_background(slide, theme.bg)

                    clusters = _cluster_ocr_lines(ocr_res.lines)
                    bullets: list[str] = []
                    title_text = f"Page {page_idx + 1}"
                    for c_idx, cluster in enumerate(clusters):
                        text = sanitize_xml_text(" ".join(ln.text for ln in cluster)).strip()
                        if not text:
                            continue
                        if c_idx == 0 and len(text) <= 90:
                            title_text = text
                        bullets.append(text[:100])
                        x0 = min(ln.bbox[0] for ln in cluster)
                        y0 = min(ln.bbox[1] for ln in cluster)
                        x1 = max(ln.bbox[2] for ln in cluster)
                        y1 = max(ln.bbox[3] for ln in cluster)
                        avg_line_h = sum(ln.bbox[3] - ln.bbox[1] for ln in cluster) / len(cluster)

                        left = max(0.3, min(width_in - 2.0, (x0 / img_w) * width_in))
                        top = max(0.3, min(height_in - 0.8, (y0 / img_h) * height_in))
                        box_w = max(1.8, min(width_in - left - 0.3, ((x1 - x0) / img_w) * width_in + 0.4))
                        box_h = max(0.45, min(height_in - top - 0.3, ((y1 - y0) / img_h) * height_in + 0.25))

                        tb = slide.shapes.add_textbox(
                            Inches(left),
                            Inches(top),
                            Inches(box_w),
                            Inches(box_h),
                        )
                        tf = tb.text_frame
                        tf.word_wrap = True
                        p = tf.paragraphs[0]
                        p.text = text
                        est_pt = max(11, min(24, int((avg_line_h / img_h) * height_in * 72 * 0.72)))
                        p.font.size = Pt(est_pt)
                        p.font.bold = c_idx == 0
                        p.font.color.rgb = theme.title_ink if c_idx == 0 else theme.body_ink

                    if not clusters:
                        add_slide_chrome(
                            slide,
                            f"Page {page_idx + 1}",
                            theme,
                            width_in,
                            height_in,
                            slide_idx,
                        )

                    outline_summary.append(
                        {
                            "index": slide_idx,
                            "title": title_text,
                            "bullets": bullets[:5],
                            "has_table": False,
                            "has_image": False,
                        }
                    )
                    continue

                # Native text PDF page
                slide = prs.slides.add_slide(blank_layout)
                if should_use_exact_layout(page):
                    groups = extract_logical_text_groups(page)
                    bg = render_text_stripped_background(src_doc, page_idx, groups, dpi=180)
                    has_image = bg is not None
                    if bg is not None:
                        bg_bytes, _ = bg
                        slide.shapes.add_picture(
                            io.BytesIO(bg_bytes),
                            Inches(0),
                            Inches(0),
                            width=Inches(width_in),
                            height=Inches(height_in),
                        )
                    else:
                        apply_slide_background(slide, theme.bg)

                    scale_x = width_in / page_w
                    scale_y = height_in / page_h
                    scale_pt = (height_in * 72.0) / page_h
                    extracted_titles: list[str] = []
                    bullets = []

                    for idx_g, grp in enumerate(groups):
                        bx0, by0, bx1, by1 = grp["bbox"]
                        right_limit = page_w - 8.0
                        for idx_o, other in enumerate(groups):
                            if idx_g == idx_o:
                                continue
                            ox0, oy0, _ox1, oy1 = other["bbox"]
                            if ox0 >= bx1 - 2.0 and not (oy1 < by0 or oy0 > by1):
                                right_limit = min(right_limit, ox0 - 6.0)

                        orig_w = max(8.0, bx1 - bx0)
                        w_pt = min(max(orig_w * 1.18, orig_w + 18.0), max(orig_w, right_limit - bx0))
                        left = max(0.05, min(width_in - 0.5, bx0 * scale_x))
                        top = max(0.05, min(height_in - 0.3, by0 * scale_y))
                        box_w = max(0.4, min(width_in - left - 0.05, w_pt * scale_x))
                        box_h = max(0.25, min(height_in - top - 0.05, ((by1 - by0) + 6.0) * scale_y))

                        tb = slide.shapes.add_textbox(
                            Inches(left),
                            Inches(top),
                            Inches(box_w),
                            Inches(box_h),
                        )
                        tf = tb.text_frame
                        tf.word_wrap = len(grp["lines"]) > 1
                        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0

                        for l_idx, line_spans in enumerate(grp["lines"]):
                            p = tf.paragraphs[0] if l_idx == 0 else tf.add_paragraph()
                            line_str = "".join(sp["text"] for sp in line_spans).strip()
                            if idx_g == 0 and l_idx == 0 and line_str:
                                extracted_titles.append(line_str[:90])
                            if l_idx == 0 and line_str:
                                bullets.append(line_str[:100])
                            for sp in line_spans:
                                run = p.add_run()
                                run.text = sp["text"]
                                run.font.name = sp["font"]
                                run.font.size = Pt(max(8.0, round(sp["size"] * scale_pt, 1)))
                                run.font.bold = bool(sp["bold"])
                                run.font.italic = bool(sp["italic"])
                                r_c, g_c, b_c = rgb_int_to_tuple(int(sp["color_int"]))
                                run.font.color.rgb = RGBColor(r_c, g_c, b_c)

                    outline_summary.append(
                        {
                            "index": slide_idx,
                            "title": extracted_titles[0] if extracted_titles else f"Page {page_idx + 1}",
                            "bullets": bullets[:5],
                            "has_table": False,
                            "has_image": has_image,
                        }
                    )
                    continue

                apply_slide_background(slide, theme.bg)
                text_dict = page.get_text("dict")
                blocks = text_dict.get("blocks", [])

                span_sizes: list[float] = []
                for blk in blocks:
                    if blk.get("type") == 0:
                        for ln in blk.get("lines", []):
                            for sp in ln.get("spans", []):
                                if sp.get("text", "").strip():
                                    span_sizes.append(float(sp.get("size", 12.0)))
                median_size = sorted(span_sizes)[len(span_sizes) // 2] if span_sizes else 12.0

                extracted_titles: list[str] = []
                bullets = []
                has_image = False

                for blk in blocks:
                    btype = blk.get("type")
                    bx0, by0, bx1, by1 = blk.get("bbox", (0, 0, page_w, page_h))
                    left = max(0.3, min(width_in - 1.5, (bx0 / page_w) * width_in))
                    top = max(0.25, min(height_in - 0.6, (by0 / page_h) * height_in))
                    box_w = max(1.2, min(width_in - left - 0.25, ((bx1 - bx0) / page_w) * width_in + 0.35))
                    box_h = max(0.4, min(height_in - top - 0.25, ((by1 - by0) / page_h) * height_in + 0.2))

                    if btype == 0:
                        lines_text: list[str] = []
                        max_span_sz = 12.0
                        for ln in blk.get("lines", []):
                            sp_texts = []
                            for sp in ln.get("spans", []):
                                t = sanitize_xml_text(sp.get("text", ""))
                                if t:
                                    sp_texts.append(t)
                                    max_span_sz = max(max_span_sz, float(sp.get("size", 12.0)))
                            joined = "".join(sp_texts).strip()
                            if joined:
                                lines_text.append(joined)
                        block_text = "\n".join(lines_text).strip()
                        if not block_text:
                            continue

                        is_heading = max_span_sz >= median_size * 1.22
                        if is_heading and not extracted_titles:
                            extracted_titles.append(block_text.splitlines()[0][:90])
                        bullets.append(block_text.splitlines()[0][:100])

                        tb = slide.shapes.add_textbox(
                            Inches(left),
                            Inches(top),
                            Inches(box_w),
                            Inches(box_h),
                        )
                        tf = tb.text_frame
                        tf.word_wrap = True
                        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                        p = tf.paragraphs[0]
                        p.text = block_text
                        p.font.size = Pt(max(11, min(26, int(max_span_sz * 1.05))))
                        p.font.bold = is_heading
                        p.font.color.rgb = theme.title_ink if is_heading else theme.body_ink

                    elif btype == 1 and blk.get("image"):
                        try:
                            raw_img = blk["image"]
                            with Image.open(io.BytesIO(raw_img)) as pil_img:
                                buf = io.BytesIO()
                                pil_img.convert("RGBA").save(buf, format="PNG")
                                slide.shapes.add_picture(
                                    io.BytesIO(buf.getvalue()),
                                    Inches(left),
                                    Inches(top),
                                    width=Inches(max(0.5, min(width_in - left - 0.25, ((bx1 - bx0) / page_w) * width_in))),
                                )
                                has_image = True
                        except Exception:
                            continue

                outline_summary.append(
                    {
                        "index": slide_idx,
                        "title": extracted_titles[0] if extracted_titles else f"Page {page_idx + 1}",
                        "bullets": bullets[:5],
                        "has_table": False,
                        "has_image": has_image,
                    }
                )

            prs.save(output_path)

    return {
        "slide_count": len(prs.slides),
        "mode": options.slide_mode,
        "warnings": warnings,
        "outline_summary": outline_summary,
        "size_bytes": output_path.stat().st_size,
    }

from __future__ import annotations

import io
from typing import Any

import pymupdf
from PIL import Image

from app.services.text_utils import sanitize_xml_text


def rgb_int_to_hex(color_int: int) -> str:
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return f"{r:02X}{g:02X}{b:02X}"


def rgb_int_to_tuple(color_int: int) -> tuple[int, int, int]:
    return ((color_int >> 16) & 0xFF, (color_int >> 8) & 0xFF, color_int & 0xFF)


def map_pdf_font_name(font_raw: str) -> str:
    clean = font_raw.split("+")[-1].split("-")[0].lower()
    if any(
        k in clean
        for k in ("kalpurush", "nikosh", "solaiman", "noto", "bengali", "bangla", "vrinda")
    ):
        return "Noto Sans Bengali"
    if any(
        k in clean
        for k in ("tiro", "tiit", "tibo", "times", "georgia", "serif", "cambria", "garamond")
    ):
        return "Georgia"
    if any(k in clean for k in ("cour", "mono", "consolas", "menlo")):
        return "Consolas"
    return "Calibri"


def should_use_exact_layout(page: pymupdf.Page) -> bool:
    """Detect whether a PDF page is slide/graphic/card-heavy rather than simple prose."""
    rect = page.rect
    page_area = max(1.0, float(rect.width * rect.height))

    # Landscape presentation slides / certificates / banners
    if rect.width > rect.height * 1.05:
        return True

    drawings = page.get_drawings()
    if len(drawings) >= 12:
        return True

    # Non-white large background rectangle or shaded card container
    for drw in drawings:
        fill = drw.get("fill")
        drw_rect = drw.get("rect")
        if fill and drw_rect:
            area_ratio = float(drw_rect.get_area()) / page_area
            is_non_white = any(c < 0.96 for c in fill[:3])
            if area_ratio > 0.25 and is_non_white:
                return True

    # Multiple horizontally scattered columns / infographic boxes
    blocks = [b for b in page.get_text("blocks") if len(b) >= 5 and b[4].strip()]
    if len(blocks) >= 8:
        distinct_x = {round(float(b[0]) / 40.0) for b in blocks}
        avg_words = sum(len(str(b[4]).split()) for b in blocks) / len(blocks)
        if len(distinct_x) >= 4 and avg_words < 18:
            return True

    return False


def extract_logical_text_groups(page: pymupdf.Page) -> list[dict[str, Any]]:
    """
    Extract PDF spans, merge spans sharing a visual baseline into clean lines with
    explicit inter-word spaces, and group tightly aligned prose lines without collapsing
    distinct headings or adjacent columns.
    """
    tdict = page.get_text(
        "dict",
        flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES,
    )

    raw_spans: list[dict[str, Any]] = []
    for blk in tdict.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines", []):
            for sp in ln.get("spans", []):
                raw_txt = sanitize_xml_text(sp.get("text", ""))
                if not raw_txt:
                    continue
                bbox = sp.get("bbox")
                if not bbox:
                    continue
                sz = float(sp.get("size", 12.0))
                flags = int(sp.get("flags", 0))
                font_raw = str(sp.get("font", "Calibri"))
                color_int = int(sp.get("color", 0))
                raw_spans.append(
                    {
                        "bbox": [float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])],
                        "text": raw_txt,
                        "size": sz,
                        "color_int": color_int,
                        "color": rgb_int_to_hex(color_int),
                        "bold": bool(flags & 16) or ("bold" in font_raw.lower()),
                        "italic": bool(flags & 2)
                        or (
                            "italic" in font_raw.lower()
                            or "oblique" in font_raw.lower()
                            or font_raw.lower().startswith("tiit")
                        ),
                        "font": map_pdf_font_name(font_raw),
                    }
                )

    if not raw_spans:
        return []

    # Sort top-to-bottom, then left-to-right so spans on the same baseline merge cleanly
    raw_spans.sort(key=lambda s: (round((s["bbox"][1] + s["bbox"][3]) * 0.5, 1), round(s["bbox"][0], 1)))

    visual_lines: list[dict[str, Any]] = []
    for sp in raw_spans:
        sx0, sy0, sx1, sy1 = sp["bbox"]
        sy_mid = (sy0 + sy1) * 0.5
        merged = False

        # Scan recent lines for same horizontal baseline & close horizontal neighbor
        for cand in reversed(visual_lines[-6:]):
            cx0, cy0, cx1, cy1 = cand["bbox"]
            cy_mid = (cy0 + cy1) * 0.5
            tol_y = max(3.5, min(sp["size"], cand["size"]) * 0.42)
            gap_x = sx0 - cx1
            max_gap = max(sp["size"], cand["size"]) * 1.8
            if abs(sy_mid - cy_mid) <= tol_y and -4.0 <= gap_x <= max_gap:
                # Preserve visual word separation if PDF encoded a kerning gap instead of space glyph
                prev_sp = cand["spans"][-1]
                if (
                    gap_x > min(sp["size"], prev_sp["size"]) * 0.18
                    and not prev_sp["text"].endswith((" ", "\t"))
                    and not sp["text"].startswith((" ", "\t"))
                ):
                    sp = {**sp, "text": " " + sp["text"]}

                cand["spans"].append(sp)
                cand["bbox"] = [min(cx0, sx0), min(cy0, sy0), max(cx1, sx1), max(cy1, sy1)]
                cand["size"] = max(cand["size"], sp["size"])
                merged = True
                break

        if not merged:
            visual_lines.append(
                {
                    "bbox": [sx0, sy0, sx1, sy1],
                    "spans": [sp],
                    "size": sp["size"],
                }
            )

    # Sort final visual lines strictly top-to-bottom, left-to-right
    for vline in visual_lines:
        vline["spans"].sort(key=lambda s: s["bbox"][0])
    visual_lines.sort(key=lambda v: (round(v["bbox"][1], 1), round(v["bbox"][0], 1)))

    # Group tightly aligned prose lines into multi-line paragraph boxes
    groups: list[dict[str, Any]] = []
    for ln in visual_lines:
        lx0, ly0, lx1, ly1 = ln["bbox"]
        placed = False
        if groups:
            prev = groups[-1]
            px0, py0, px1, py1 = prev["bbox"]
            gap_y = ly0 - py1
            same_col = abs(lx0 - px0) <= 6.5
            same_size = abs(ln["size"] - prev["size"]) <= 1.2
            tight_line = -2.0 <= gap_y <= max(5.5, prev["size"] * 0.55)
            if same_col and same_size and tight_line:
                prev["lines"].append(ln["spans"])
                prev["line_bboxes"].append([lx0, ly0, lx1, ly1])
                prev["bbox"] = [min(px0, lx0), min(py0, ly0), max(px1, lx1), max(py1, ly1)]
                placed = True

        if not placed:
            groups.append(
                {
                    "bbox": [lx0, ly0, lx1, ly1],
                    "line_bboxes": [[lx0, ly0, lx1, ly1]],
                    "lines": [ln["spans"]],
                    "size": ln["size"],
                }
            )

    return groups


def render_text_stripped_background(
    src_doc: pymupdf.Document,
    page_idx: int,
    groups: list[dict[str, Any]],
    dpi: int = 180,
) -> tuple[bytes, str] | None:
    """
    Render page artwork, colored shapes, charts, and backgrounds with all text
    non-destructively removed. Returns (image_bytes, 'png'|'jpg') or None if pure white.
    """
    bg_doc = pymupdf.open()
    try:
        bg_doc.insert_pdf(src_doc, from_page=page_idx, to_page=page_idx)
        bg_page = bg_doc[0]
        for grp in groups:
            for lx0, ly0, lx1, ly1 in grp.get("line_bboxes", [grp["bbox"]]):
                bg_page.add_redact_annot(
                    pymupdf.Rect(lx0 - 0.6, ly0 - 0.6, lx1 + 0.6, ly1 + 0.6),
                    fill=None,
                )
        if groups:
            bg_page.apply_redactions(
                images=pymupdf.PDF_REDACT_IMAGE_NONE,
                graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
            )
        pix = bg_page.get_pixmap(dpi=dpi, alpha=False)
    finally:
        bg_doc.close()

    with Image.frombytes("RGB", (pix.width, pix.height), pix.samples) as img:
        extrema = img.getextrema()
        if all(lo >= 253 for lo, _hi in extrema):
            return None

        png_buf = io.BytesIO()
        img.save(png_buf, format="PNG", optimize=True)
        png_bytes = png_buf.getvalue()
        if len(png_bytes) <= 350_000:
            return png_bytes, "png"

        jpg_buf = io.BytesIO()
        img.save(jpg_buf, format="JPEG", quality=90, optimize=True)
        jpg_bytes = jpg_buf.getvalue()
        if len(jpg_bytes) < len(png_bytes):
            return jpg_bytes, "jpg"
        return png_bytes, "png"

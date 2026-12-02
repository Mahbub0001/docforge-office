from __future__ import annotations

import io
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import pikepdf
import pymupdf
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Inches, Pt
from pdf2docx import Converter

from app.models.schemas import CapabilitiesResponse, ConversionOptions
from app.services.converters.pdf_layout_utils import (
    extract_logical_text_groups,
    render_text_stripped_background,
    should_use_exact_layout,
)
from app.services.exceptions import ConversionError, NeedsPasswordError
from app.services.ocr_service import run_ocr_on_image
from app.services.text_utils import parse_page_ranges, sanitize_xml_text

__all__ = [
    "NeedsPasswordError",
    "convert_pdf_to_docx",
    "sanitize_docx_xml_in_place",
    "unlock_pdf",
]


def _pt_to_emu(pt: float) -> int:
    return int(round(pt * 12700))


def _escape_xml(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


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


def _split_glued_token(token: str, vocab: set[str]) -> str:
    """Split a long glued alpha token if it cleanly decomposes into known PDF vocabulary words."""
    lower = token.lower()
    if len(lower) < 8 or lower in vocab or not lower.isalpha():
        return token

    # Try 2-word split first, preferring balanced splits of known >= 2-char words
    for i in range(2, len(lower) - 1):
        left, right = lower[:i], lower[i:]
        if left in vocab and right in vocab:
            return f"{token[:i]} {token[i:]}"

    # Try 3-word split for triple-glued spans
    for i in range(2, len(lower) - 3):
        if lower[:i] not in vocab:
            continue
        for j in range(i + 2, len(lower) - 1):
            if lower[i:j] in vocab and lower[j:] in vocab:
                return f"{token[:i]} {token[i:j]} {token[j:]}"

    return token


def _repair_glued_words_in_docx(docx_path: Path, pdf_doc: pymupdf.Document) -> None:
    """Repair glued adjacent words produced by pdf2docx using the PDF's own word list."""
    vocab: set[str] = set()
    for page in pdf_doc:
        for word_info in page.get_text("words"):
            w = str(word_info[4]).strip().lower()
            w_clean = re.sub(r"^[^a-z]+|[^a-z]+$", "", w)
            if len(w_clean) >= 2 and w_clean.isalpha():
                vocab.add(w_clean)

    if not vocab:
        return

    doc = Document(docx_path)
    changed = False

    def _fix_text(txt: str) -> str:
        nonlocal changed
        parts = re.split(r"([A-Za-z]{8,})", txt)
        if len(parts) <= 1:
            return txt
        out = []
        for part in parts:
            if part.isalpha() and len(part) >= 8:
                repaired = _split_glued_token(part, vocab)
                if repaired != part:
                    changed = True
                out.append(repaired)
            else:
                out.append(part)
        return "".join(out)

    def _fix_paragraphs(paragraphs) -> None:
        for para in paragraphs:
            for run in para.runs:
                if run.text:
                    run.text = _fix_text(run.text)

    def _fix_tables(tables) -> None:
        for table in tables:
            for row in table.rows:
                for cell in row.cells:
                    _fix_paragraphs(cell.paragraphs)
                    _fix_tables(cell.tables)

    _fix_paragraphs(doc.paragraphs)
    _fix_tables(doc.tables)
    if changed:
        doc.save(docx_path)


def _page_is_scanned(page: pymupdf.Page) -> bool:
    non_ws = len("".join(page.get_text("text").split()))
    return non_ws < 20 and len(page.get_images(full=False)) > 0


def _build_background_anchor_xml(
    rId: str, width_emu: int, height_emu: int, doc_pr_id: int, img_ext: str
) -> str:
    return f'''<w:drawing {nsdecls("w", "wp", "a", "pic", "r")}>
      <wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="1" behindDoc="1" locked="0" layoutInCell="1" allowOverlap="1">
        <wp:simplePos x="0" y="0"/>
        <wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>
        <wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>
        <wp:extent cx="{width_emu}" cy="{height_emu}"/>
        <wp:effectExtent l="0" t="0" r="0" b="0"/>
        <wp:wrapNone/>
        <wp:docPr id="{doc_pr_id}" name="PageBackground{doc_pr_id}"/>
        <wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>
        <a:graphic>
          <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
            <pic:pic>
              <pic:nvPicPr>
                <pic:cNvPr id="0" name="bg.{img_ext}"/>
                <pic:cNvPicPr/>
              </pic:nvPicPr>
              <pic:blipFill>
                <a:blip r:embed="{rId}"/>
                <a:stretch><a:fillRect/></a:stretch>
              </pic:blipFill>
              <pic:spPr>
                <a:xfrm><a:off x="0" y="0"/><a:ext cx="{width_emu}" cy="{height_emu}"/></a:xfrm>
                <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
              </pic:spPr>
            </pic:pic>
          </a:graphicData>
        </a:graphic>
      </wp:anchor>
    </w:drawing>'''


def _build_textbox_xml(
    x_emu: int,
    y_emu: int,
    w_emu: int,
    h_emu: int,
    lines_runs: list[list[dict[str, Any]]],
    doc_pr_id: int,
    z_index: int,
    single_line: bool,
) -> str:
    paras_xml = []
    for line_spans in lines_runs:
        runs_xml = []
        for sp in line_spans:
            txt = _escape_xml(sp["text"])
            size_half_pt = max(8, int(round(sp["size"] * 2)))
            color_hex = sp["color"]
            b_tag = "<w:b/>" if sp["bold"] else ""
            i_tag = "<w:i/>" if sp["italic"] else ""
            font_name = _escape_xml(sp["font"])
            runs_xml.append(
                f'<w:r><w:rPr><w:rFonts w:ascii="{font_name}" w:hAnsi="{font_name}" w:cs="{font_name}"/>'
                f'{b_tag}{i_tag}<w:color w:val="{color_hex}"/><w:sz w:val="{size_half_pt}"/><w:szCs w:val="{size_half_pt}"/></w:rPr>'
                f'<w:t xml:space="preserve">{txt}</w:t></w:r>'
            )
        paras_xml.append(
            '<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
            + "".join(runs_xml)
            + "</w:p>"
        )
    txbx_inner = "".join(paras_xml)
    x_pt = x_emu / 12700.0
    y_pt = y_emu / 12700.0
    w_pt = w_emu / 12700.0
    h_pt = h_emu / 12700.0
    wrap_mode = "none" if single_line else "square"
    vml_wrap = "mso-wrap-style:none;" if single_line else ""

    return f'''<mc:AlternateContent {nsdecls("w", "wp", "a")} xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" xmlns:v="urn:schemas-microsoft-com:vml">
      <mc:Choice Requires="wps">
        <w:drawing>
          <wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{z_index}" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
            <wp:simplePos x="0" y="0"/>
            <wp:positionH relativeFrom="page"><wp:posOffset>{x_emu}</wp:posOffset></wp:positionH>
            <wp:positionV relativeFrom="page"><wp:posOffset>{y_emu}</wp:posOffset></wp:positionV>
            <wp:extent cx="{w_emu}" cy="{h_emu}"/>
            <wp:effectExtent l="0" t="0" r="0" b="0"/>
            <wp:wrapNone/>
            <wp:docPr id="{doc_pr_id}" name="TextBox{doc_pr_id}"/>
            <wp:cNvGraphicFramePr/>
            <a:graphic>
              <a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
                <wps:wsp>
                  <wps:cNvSpPr txBox="1"/>
                  <wps:spPr>
                    <a:xfrm><a:off x="0" y="0"/><a:ext cx="{w_emu}" cy="{h_emu}"/></a:xfrm>
                    <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
                    <a:noFill/>
                    <a:ln><a:noFill/></a:ln>
                  </wps:spPr>
                  <wps:txbx>
                    <w:txbxContent>{txbx_inner}</w:txbxContent>
                  </wps:txbx>
                  <wps:bodyPr rot="0" vert="horz" wrap="{wrap_mode}" lIns="0" tIns="0" rIns="0" bIns="0" anchor="t" anchorCtr="0">
                    <a:spAutoFit/>
                  </wps:bodyPr>
                </wps:wsp>
              </a:graphicData>
            </a:graphic>
          </wp:anchor>
        </w:drawing>
      </mc:Choice>
      <mc:Fallback>
        <w:pict>
          <v:shape id="TextBox{doc_pr_id}" type="#_x0000_t202" style="position:absolute;margin-left:{x_pt:.2f}pt;margin-top:{y_pt:.2f}pt;width:{w_pt:.2f}pt;height:{h_pt:.2f}pt;z-index:{z_index};{vml_wrap}mso-position-horizontal-relative:page;mso-position-vertical-relative:page" filled="f" stroked="f">
            <v:textbox inset="0,0,0,0" style="mso-fit-shape-to-text:t"><w:txbxContent>{txbx_inner}</w:txbxContent></v:textbox>
          </v:shape>
        </w:pict>
      </mc:Fallback>
    </mc:AlternateContent>'''


def _build_layout_exact_docx(
    eff_doc: pymupdf.Document,
    output_path: Path,
    options: ConversionOptions,
    capabilities: CapabilitiesResponse,
) -> tuple[list[str], str]:
    """
    Build a high-fidelity, editable .docx preserving exact page dimensions,
    vector/card/background visuals, and positioned editable text boxes.
    """
    doc = Document()
    warnings: list[str] = []
    engine_used = "layout_exact"
    obj_id = 10
    ocr_warned = False

    for idx in range(len(eff_doc)):
        page = eff_doc[idx]
        rect = page.rect
        if idx == 0:
            section = doc.sections[0]
            para = doc.add_paragraph()
        else:
            section = doc.add_section()
            para = doc.add_paragraph()

        section.page_width = Pt(rect.width)
        section.page_height = Pt(rect.height)
        section.top_margin = Pt(0)
        section.bottom_margin = Pt(0)
        section.left_margin = Pt(0)
        section.right_margin = Pt(0)
        section.header_distance = Pt(0)
        section.footer_distance = Pt(0)
        para.paragraph_format.space_before = Pt(0)
        para.paragraph_format.space_after = Pt(0)

        if _page_is_scanned(page):
            if options.ocr_enabled:
                zoom = 250 / 72.0
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
                ocr_res = run_ocr_on_image(pix.tobytes("png"), options.ocr_language, capabilities)
                engine_used = f"layout_exact+{ocr_res.engine_used}"
                img_w = max(1.0, float(pix.width))
                img_h = max(1.0, float(pix.height))
                for ln in ocr_res.lines:
                    bx0, by0, bx1, by1 = ln.bbox
                    x_pt = (bx0 / img_w) * rect.width
                    y_pt = (by0 / img_h) * rect.height
                    w_pt = max(12.0, ((bx1 - bx0) / img_w) * rect.width + 16.0)
                    h_pt = max(12.0, ((by1 - by0) / img_h) * rect.height + 4.0)
                    est_sz = max(9.0, min(28.0, ((by1 - by0) / img_h) * rect.height * 0.78))
                    r_tb = para.add_run()
                    r_tb._r.append(
                        parse_xml(
                            _build_textbox_xml(
                                _pt_to_emu(x_pt),
                                _pt_to_emu(y_pt),
                                _pt_to_emu(min(w_pt, rect.width - x_pt)),
                                _pt_to_emu(h_pt),
                                [
                                    [
                                        {
                                            "text": sanitize_xml_text(ln.text),
                                            "size": est_sz,
                                            "color": "0F172A",
                                            "bold": False,
                                            "italic": False,
                                            "font": "Noto Sans Bengali"
                                            if options.ocr_language == "ben+eng"
                                            else "Calibri",
                                        }
                                    ]
                                ],
                                obj_id,
                                251658240 + obj_id,
                                single_line=True,
                            )
                        )
                    )
                    obj_id += 1
            else:
                if not ocr_warned:
                    warnings.append("Scanned pages embedded as images (OCR disabled).")
                    ocr_warned = True
                pix = page.get_pixmap(dpi=180, alpha=False)
                rel_id, _ = doc.part.get_or_add_image(io.BytesIO(pix.tobytes("png")))
                r = para.add_run()
                r._r.append(
                    parse_xml(
                        _build_background_anchor_xml(
                            rel_id,
                            _pt_to_emu(rect.width),
                            _pt_to_emu(rect.height),
                            obj_id,
                            "png",
                        )
                    )
                )
                obj_id += 1
            continue

        groups = extract_logical_text_groups(page)
        bg = render_text_stripped_background(eff_doc, idx, groups, dpi=180)
        if bg is not None:
            bg_bytes, bg_ext = bg
            rel_id, _ = doc.part.get_or_add_image(io.BytesIO(bg_bytes))
            r = para.add_run()
            r._r.append(
                parse_xml(
                    _build_background_anchor_xml(
                        rel_id,
                        _pt_to_emu(rect.width),
                        _pt_to_emu(rect.height),
                        obj_id,
                        bg_ext,
                    )
                )
            )
            obj_id += 1

        for i, grp in enumerate(groups):
            bx0, by0, bx1, by1 = grp["bbox"]
            right_limit = float(rect.width) - 8.0
            for j, other in enumerate(groups):
                if i == j:
                    continue
                ox0, oy0, ox1, oy1 = other["bbox"]
                if ox0 >= bx1 - 2.0 and not (oy1 < by0 or oy0 > by1):
                    right_limit = min(right_limit, ox0 - 6.0)

            orig_w = max(8.0, bx1 - bx0)
            w_pt = min(max(orig_w * 1.18, orig_w + 18.0), max(orig_w, right_limit - bx0))
            h_pt = max(12.0, (by1 - by0) + 4.0)
            single_line = len(grp["lines"]) == 1

            r_tb = para.add_run()
            r_tb._r.append(
                parse_xml(
                    _build_textbox_xml(
                        _pt_to_emu(max(0.0, bx0)),
                        _pt_to_emu(max(0.0, by0)),
                        _pt_to_emu(w_pt),
                        _pt_to_emu(h_pt),
                        grp["lines"],
                        obj_id,
                        251658240 + obj_id,
                        single_line=single_line,
                    )
                )
            )
            obj_id += 1

    doc.save(output_path)
    return warnings, engine_used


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
    """Convert native, graphic/slide, scanned, or password-protected PDF to a sanitized .docx."""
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

            use_exact_layout = False
            if options.pdf_layout_mode == "exact_layout":
                use_exact_layout = True
            elif options.pdf_layout_mode == "auto" and not all_scanned:
                graphic_pages = sum(1 for i in range(eff_pages) if should_use_exact_layout(eff_doc[i]))
                use_exact_layout = graphic_pages * 2 >= eff_pages

            if use_exact_layout:
                exact_warnings, engine_used = _build_layout_exact_docx(
                    eff_doc, output_path, options, capabilities
                )
                warnings.extend(exact_warnings)
            elif all_scanned:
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
                _repair_glued_words_in_docx(output_path, eff_doc)
                sanitize_docx_xml_in_place(output_path)

    return {
        "engine_used": engine_used,
        "page_count": eff_pages,
        "warnings": warnings,
        "size_bytes": output_path.stat().st_size,
    }

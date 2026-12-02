from __future__ import annotations

import base64
import zipfile
from pathlib import Path
from typing import Any

import pymupdf
from docx import Document
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from app.models.schemas import PreviewPageItem, PreviewResponse, SlideSummaryItem
from app.services.text_utils import sanitize_xml_text


def render_pdf_page_png(pdf_path: Path, page_num: int, dpi: int = 120) -> bytes:
    """Render a 1-indexed PDF page to PNG bytes."""
    zoom = dpi / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)
    with pymupdf.open(pdf_path) as doc:
        if page_num < 1 or page_num > len(doc):
            raise ValueError(f"Page {page_num} out of bounds (1-{len(doc)}).")
        pix = doc[page_num - 1].get_pixmap(matrix=matrix)
        return pix.tobytes("png")


def generate_preview_for_file(
    file_path: Path,
    preview_dir: Path | None = None,
    job_id: str | None = None,
    stats: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    max_pages: int = 12,
    include_data_urls: bool = False,
) -> PreviewResponse:
    """Generate image thumbnails (PDF/images) or structured outline cards (PPTX/DOCX/ZIP)."""
    stats = dict(stats or {})
    warnings = list(warnings or [])
    ext = file_path.suffix.lower().lstrip(".")

    if ext == "pdf":
        if preview_dir is not None:
            preview_dir.mkdir(parents=True, exist_ok=True)
        zoom = 120 / 72.0
        matrix = pymupdf.Matrix(zoom, zoom)
        pages: list[PreviewPageItem] = []
        with pymupdf.open(file_path) as doc:
            total_pages = len(doc)
            count = min(max_pages, total_pages)
            for idx in range(count):
                page_num = idx + 1
                pix = doc[idx].get_pixmap(matrix=matrix)
                png_bytes = pix.tobytes("png")
                url: str | None = None
                data_url: str | None = None
                if preview_dir is not None and job_id is not None:
                    (preview_dir / f"page_{page_num:03d}.png").write_bytes(png_bytes)
                    url = f"/api/engine/jobs/{job_id}/preview/page/{page_num}"
                if include_data_urls:
                    b64 = base64.b64encode(png_bytes).decode("ascii")
                    data_url = f"data:image/png;base64,{b64}"
                pages.append(
                    PreviewPageItem(
                        page=page_num,
                        url=url,
                        data_url=data_url,
                        width=pix.width,
                        height=pix.height,
                    )
                )
        return PreviewResponse(
            job_id=job_id,
            kind="images",
            total_pages=total_pages,
            rendered_pages=len(pages),
            pages=pages,
            warnings=warnings,
            stats=stats,
        )

    if ext in {"png", "jpg", "jpeg", "webp", "bmp", "tiff"}:
        with Image.open(file_path) as img:
            width, height = img.size
        raw_bytes = file_path.read_bytes()
        url = f"/api/engine/jobs/{job_id}/preview/page/1" if job_id else None
        data_url = None
        if preview_dir is not None:
            preview_dir.mkdir(parents=True, exist_ok=True)
            with Image.open(file_path) as img:
                img.convert("RGB").save(preview_dir / "page_001.png", format="PNG")
        if include_data_urls:
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            mime = "image/jpeg" if ext in {"jpg", "jpeg"} else f"image/{ext}"
            data_url = f"data:{mime};base64,{b64}"
        return PreviewResponse(
            job_id=job_id,
            kind="images",
            total_pages=1,
            rendered_pages=1,
            pages=[
                PreviewPageItem(
                    page=1,
                    url=url,
                    data_url=data_url,
                    width=width,
                    height=height,
                )
            ],
            warnings=warnings,
            stats=stats,
        )

    if ext == "pptx":
        outline = stats.get("outline_summary")
        slides: list[SlideSummaryItem] = []
        if isinstance(outline, list) and outline:
            for item in outline:
                slides.append(SlideSummaryItem.model_validate(item))
        else:
            prs = Presentation(file_path)
            for idx, slide in enumerate(prs.slides, start=1):
                texts = [
                    sanitize_xml_text(sh.text).strip()
                    for sh in slide.shapes
                    if sh.has_text_frame and sh.text.strip()
                ]
                title = texts[0].splitlines()[0][:90] if texts else f"Slide {idx}"
                bullets = [t.splitlines()[0][:100] for t in texts[1:6]]
                has_table = any(sh.has_table for sh in slide.shapes)
                has_image = any(sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in slide.shapes)
                slides.append(
                    SlideSummaryItem(
                        index=idx,
                        title=title,
                        bullets=bullets,
                        has_table=has_table,
                        has_image=has_image,
                    )
                )
        return PreviewResponse(
            job_id=job_id,
            kind="slides_summary",
            total_pages=len(slides),
            rendered_pages=len(slides),
            slides=slides,
            warnings=warnings,
            stats=stats,
        )

    if ext == "docx":
        doc = Document(file_path)
        paragraphs = [
            sanitize_xml_text(p.text).strip()
            for p in doc.paragraphs
            if sanitize_xml_text(p.text).strip()
        ]
        return PreviewResponse(
            job_id=job_id,
            kind="doc_summary",
            total_pages=max(1, len(paragraphs) // 18 + 1),
            rendered_pages=min(25, len(paragraphs)),
            paragraphs=paragraphs[:25],
            warnings=warnings,
            stats=stats,
        )

    if ext == "zip":
        entries: list[str] = []
        with zipfile.ZipFile(file_path, "r") as zf:
            infos = zf.infolist()
            for info in infos[:30]:
                entries.append(f"{info.filename} ({info.file_size:,} bytes)")
            total = len(infos)
        return PreviewResponse(
            job_id=job_id,
            kind="doc_summary",
            total_pages=total,
            rendered_pages=len(entries),
            paragraphs=entries,
            warnings=warnings,
            stats=stats,
        )

    return PreviewResponse(
        job_id=job_id,
        kind="doc_summary",
        total_pages=1,
        rendered_pages=0,
        paragraphs=[],
        warnings=warnings,
        stats=stats,
    )

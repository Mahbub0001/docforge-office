from __future__ import annotations

import io
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import img2pdf
import pikepdf
import pymupdf
from PIL import Image, ImageOps

from app.models.schemas import ConversionOptions
from app.services.converters.pdf_to_docx import unlock_pdf
from app.services.exceptions import ConversionError
from app.services.text_utils import parse_page_ranges

_MM_TO_PT = 72.0 / 25.4
_PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "a4": (210.0, 297.0),
    "letter": (215.9, 279.4),
}


def _normalize_image_bytes(path: Path) -> tuple[bytes, int, int]:
    """Apply EXIF transpose, flatten alpha onto white, and emit RGB bytes without stale EXIF."""
    with Image.open(path) as raw_img:
        img = ImageOps.exif_transpose(raw_img)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            rgb = bg
        elif img.mode != "RGB":
            rgb = img.convert("RGB")
        else:
            rgb = img.copy()

        width, height = rgb.size
        buf = io.BytesIO()
        if (raw_img.format or "").upper() == "JPEG":
            rgb.save(buf, format="JPEG", quality=94)
        else:
            rgb.save(buf, format="PNG")
        return buf.getvalue(), width, height


def convert_images_to_pdf(
    image_paths: list[Path],
    output_path: Path,
    options: ConversionOptions,
) -> dict[str, Any]:
    """Combine one or more EXIF-normalized images into a single PDF."""
    if not image_paths:
        raise ConversionError("At least one image is required.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    margin_pt = float(options.margin_mm) * _MM_TO_PT
    combined = pikepdf.Pdf.new()

    try:
        for img_path in image_paths:
            img_bytes, iw, ih = _normalize_image_bytes(img_path)

            if options.page_size in _PAPER_SIZES_MM:
                w_mm, h_mm = _PAPER_SIZES_MM[options.page_size]
                short_pt, long_pt = min(w_mm, h_mm) * _MM_TO_PT, max(w_mm, h_mm) * _MM_TO_PT
                is_landscape = (
                    options.orientation == "landscape"
                    or (options.orientation == "auto" and iw > ih)
                )
                page_w, page_h = (long_pt, short_pt) if is_landscape else (short_pt, long_pt)
                layout_fun = img2pdf.get_layout_fun(
                    pagesize=(page_w, page_h),
                    border=(margin_pt, margin_pt) if margin_pt > 0 else None,
                )
            else:
                if margin_pt > 0:
                    layout_fun = img2pdf.get_layout_fun(
                        pagesize=(float(iw) + 2 * margin_pt, float(ih) + 2 * margin_pt),
                        border=(margin_pt, margin_pt),
                    )
                else:
                    layout_fun = img2pdf.get_layout_fun(None)

            single_pdf_bytes = img2pdf.convert(img_bytes, layout_fun=layout_fun)
            with pikepdf.open(io.BytesIO(single_pdf_bytes)) as single_pdf:
                combined.pages.extend(single_pdf.pages)

        combined.save(output_path)
    finally:
        combined.close()

    return {
        "page_count": len(image_paths),
        "size_bytes": output_path.stat().st_size,
    }


def convert_pdf_to_images(
    input_path: Path,
    output_dir: Path,
    stem: str,
    options: ConversionOptions,
) -> tuple[Path, str]:
    """Render PDF pages to PNG/JPG (single file for 1 page, zero-padded ZIP for multiple)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    fmt = options.image_format.lower()
    ext = "jpg" if fmt in {"jpg", "jpeg"} else "png"
    mime = "image/jpeg" if ext == "jpg" else "image/png"
    zoom = float(options.dpi) / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)

    with tempfile.TemporaryDirectory(prefix="docforge_pdf2img_") as tmp:
        tmp_dir = Path(tmp)
        unlocked = unlock_pdf(input_path, tmp_dir / "unlocked.pdf", options.password)

        rendered_paths: list[Path] = []
        with pymupdf.open(unlocked) as doc:
            total_pages = len(doc)
            if total_pages == 0:
                raise ConversionError("PDF contains 0 pages.")
            selected_pages = (
                parse_page_ranges(options.page_range, total_pages)
                if options.page_range
                else list(range(1, total_pages + 1))
            )

            for idx, page_num in enumerate(selected_pages, start=1):
                pix = doc[page_num - 1].get_pixmap(matrix=matrix)
                filename = f"{stem}_page_{idx:03d}.{ext}"
                target = tmp_dir / filename
                if ext == "jpg":
                    with Image.frombytes("RGB", (pix.width, pix.height), pix.samples) as im:
                        im.save(target, format="JPEG", quality=92)
                else:
                    pix.save(str(target))
                rendered_paths.append(target)

        if len(rendered_paths) == 1:
            final_single = output_dir / rendered_paths[0].name
            final_single.write_bytes(rendered_paths[0].read_bytes())
            return final_single, mime

        zip_path = output_dir / f"{stem}_images.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file_path in rendered_paths:
                zf.write(file_path, arcname=file_path.name)
        return zip_path, "application/zip"

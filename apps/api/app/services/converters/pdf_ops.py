from __future__ import annotations

import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import pikepdf
import pymupdf

from app.models.schemas import ConversionOptions
from app.services.converters.pdf_to_docx import unlock_pdf
from app.services.exceptions import ConversionError
from app.services.text_utils import parse_page_range_groups, parse_page_ranges


def _copy_top_level_outlines(
    src_pdf: pikepdf.Pdf,
    dst_pdf: pikepdf.Pdf,
    page_offset: int,
) -> None:
    """Safely append top-level outline entries from src_pdf onto dst_pdf."""
    try:
        page_obj_to_idx = {page.obj.objgen: idx for idx, page in enumerate(src_pdf.pages)}
        with src_pdf.open_outline() as src_ol, dst_pdf.open_outline() as dst_ol:
            for item in src_ol.root:
                target_idx: int | None = None
                dest = getattr(item, "destination", None)
                if isinstance(dest, (list, pikepdf.Array)) and len(dest) > 0:
                    first = dest[0]
                    if hasattr(first, "objgen"):
                        local_idx = page_obj_to_idx.get(first.objgen)
                        if local_idx is not None:
                            target_idx = page_offset + local_idx
                if target_idx is not None and 0 <= target_idx < len(dst_pdf.pages):
                    cloned = pikepdf.OutlineItem(
                        item.title,
                        destination=[dst_pdf.pages[target_idx].obj, pikepdf.Name("/Fit")],
                    )
                    dst_ol.root.append(cloned)
    except Exception:
        # Malformed source outlines should never fail a PDF merge
        pass


def merge_pdfs(
    items: list[tuple[Path, str | None]],
    output_path: Path,
    passwords: list[str | None] | None = None,
) -> dict[str, Any]:
    """Merge 2+ PDFs in order with optional per-file page ranges, unlocking, and outlines."""
    if not items:
        raise ConversionError("At least one PDF file is required to merge.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    dst = pikepdf.Pdf.new()

    with tempfile.TemporaryDirectory(prefix="docforge_merge_") as tmp:
        tmp_dir = Path(tmp)
        opened_sources: list[pikepdf.Pdf] = []
        try:
            for idx, (path, range_spec) in enumerate(items):
                pw = passwords[idx] if passwords and idx < len(passwords) else None
                unlocked = unlock_pdf(
                    path,
                    tmp_dir / f"unlocked_{idx}.pdf",
                    password=pw,
                    file_index=idx,
                )
                src = pikepdf.open(unlocked)
                opened_sources.append(src)
                total = len(src.pages)
                page_offset = len(dst.pages)

                if range_spec and range_spec.strip():
                    selected = parse_page_ranges(range_spec, total)
                    for page_num in selected:
                        dst.pages.append(src.pages[page_num - 1])
                else:
                    dst.pages.extend(src.pages)
                    _copy_top_level_outlines(src, dst, page_offset)

            total_merged_pages = len(dst.pages)
            dst.save(output_path)
        finally:
            for src in opened_sources:
                try:
                    src.close()
                except Exception:
                    pass
            dst.close()

    return {
        "page_count": total_merged_pages,
        "input_count": len(items),
        "size_bytes": output_path.stat().st_size,
    }


def split_pdf(
    input_path: Path,
    output_dir: Path,
    stem: str,
    options: ConversionOptions,
) -> tuple[Path, str]:
    """Split PDF by every page, custom range groups, or fixed page chunks."""
    output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="docforge_split_") as tmp:
        tmp_dir = Path(tmp)
        unlocked = unlock_pdf(input_path, tmp_dir / "unlocked.pdf", options.password)

        with pikepdf.open(unlocked) as src:
            total = len(src.pages)
            if total == 0:
                raise ConversionError("PDF contains 0 pages.")

            if options.split_mode == "every_page":
                groups = [[i] for i in range(1, total + 1)]
            elif options.split_mode == "ranges":
                groups = parse_page_range_groups(options.page_range or "", total)
            elif options.split_mode == "fixed_chunk":
                step = max(1, int(options.split_chunk_size))
                groups = [
                    list(range(start, min(start + step, total + 1)))
                    for start in range(1, total + 1, step)
                ]
            else:
                raise ConversionError(f"Unsupported split mode '{options.split_mode}'.")

            produced_files: list[Path] = []
            for idx, page_nums in enumerate(groups, start=1):
                part = pikepdf.Pdf.new()
                try:
                    for page_num in page_nums:
                        part.pages.append(src.pages[page_num - 1])
                    suffix = (
                        f"page_{idx:03d}.pdf"
                        if options.split_mode == "every_page"
                        else f"part_{idx:02d}.pdf"
                    )
                    part_path = tmp_dir / f"{stem}_{suffix}"
                    part.save(part_path)
                    produced_files.append(part_path)
                finally:
                    part.close()

        if len(produced_files) == 1:
            final_pdf = output_dir / produced_files[0].name
            shutil.copyfile(produced_files[0], final_pdf)
            return final_pdf, "application/pdf"

        zip_path = output_dir / f"{stem}_split.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for part_path in produced_files:
                zf.write(part_path, arcname=part_path.name)
        return zip_path, "application/zip"


def compress_pdf(
    input_path: Path,
    output_path: Path,
    options: ConversionOptions,
) -> dict[str, Any]:
    """Compress PDF streams & resample images with anti-bloat original-bytes guard."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    original_bytes = input_path.stat().st_size

    preset_map = {
        "high_quality": (200, 85),
        "balanced": (144, 72),
        "maximum": (96, 55),
    }
    target_dpi, quality = preset_map.get(options.compression_preset, (144, 72))

    with tempfile.TemporaryDirectory(prefix="docforge_compress_") as tmp:
        tmp_dir = Path(tmp)
        unlocked = unlock_pdf(input_path, tmp_dir / "unlocked.pdf", options.password)
        fitz_out = tmp_dir / "fitz_comp.pdf"
        pike_out = tmp_dir / "pike_comp.pdf"

        with pymupdf.open(unlocked) as doc:
            page_count = len(doc)
            try:
                doc.rewrite_images(
                    dpi_threshold=target_dpi,
                    dpi_target=target_dpi,
                    quality=quality,
                    lossy=True,
                    lossless=True,
                    bitonal=True,
                )
            except Exception:
                pass
            doc.save(fitz_out, garbage=4, deflate=True, clean=True)

        with pikepdf.open(fitz_out) as pdf:
            pdf.save(
                pike_out,
                compress_streams=True,
                recompress_flate=True,
                object_stream_mode=pikepdf.ObjectStreamMode.generate,
            )

        candidate_bytes = pike_out.stat().st_size
        if candidate_bytes >= original_bytes:
            shutil.copyfile(input_path, output_path)
            return {
                "page_count": page_count,
                "original_bytes": original_bytes,
                "compressed_bytes": original_bytes,
                "saved_percent": 0.0,
                "anti_bloat_kept_original": True,
                "size_bytes": original_bytes,
            }

        shutil.move(str(pike_out), str(output_path))
        saved_pct = round((1.0 - candidate_bytes / max(1, original_bytes)) * 100.0, 2)
        return {
            "page_count": page_count,
            "original_bytes": original_bytes,
            "compressed_bytes": candidate_bytes,
            "saved_percent": saved_pct,
            "anti_bloat_kept_original": False,
            "size_bytes": candidate_bytes,
        }

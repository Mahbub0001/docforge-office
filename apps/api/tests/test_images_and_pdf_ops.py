import io
import zipfile
from pathlib import Path

import pikepdf
import pymupdf
import pytest
from PIL import Image

from app.models.schemas import ConversionOptions
from app.services.converters.images_pdf import convert_images_to_pdf, convert_pdf_to_images
from app.services.converters.pdf_ops import compress_pdf, merge_pdfs, split_pdf
from app.services.exceptions import NeedsPasswordError


def _make_pdf(path: Path, num_pages: int, label_prefix: str = "Page") -> None:
    doc = pymupdf.open()
    for i in range(1, num_pages + 1):
        p = doc.new_page()
        p.insert_text((72, 72), f"{label_prefix} {i}", fontsize=16)
    doc.save(path)
    doc.close()


def _make_high_res_image_pdf(path: Path) -> None:
    # Create noisy/textured 1600x1200 image embedded uncompressed/lossless to ensure compression saves bytes
    import random

    rng = random.Random(42)
    img = Image.new("RGB", (1400, 1000))
    px = img.load()
    for y in range(0, 1000, 2):
        for x in range(0, 1400, 2):
            val = rng.randint(40, 220)
            px[x, y] = (val, (val + 40) % 255, (val + 80) % 255)
            px[x + 1, y] = px[x, y]
            px[x, y + 1] = px[x, y]
            px[x + 1, y + 1] = px[x, y]

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=450)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(path)
    doc.close()


def test_images_to_pdf_exif_and_rgba_transparency(tmp_path: Path):
    # RGBA PNG with semi-transparent margin
    rgba_path = tmp_path / "logo.png"
    rgba = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    for x in range(50, 250):
        for y in range(40, 160):
            rgba.putpixel((x, y), (29, 78, 216, 200))
    rgba.save(rgba_path, format="PNG")

    # JPEG with EXIF orientation tag = 6 (90 deg CW rotation -> 200x400 becomes 400x200)
    jpg_path = tmp_path / "rotated.jpg"
    jpg = Image.new("RGB", (200, 400), color=(30, 60, 90))
    exif = Image.Exif()
    exif[274] = 6  # Orientation tag
    jpg.save(jpg_path, format="JPEG", exif=exif.tobytes())

    out_pdf = tmp_path / "album.pdf"
    meta = convert_images_to_pdf(
        [rgba_path, jpg_path],
        out_pdf,
        ConversionOptions(page_size="a4", orientation="auto", margin_mm=10),
    )
    assert out_pdf.is_file()
    assert meta["page_count"] == 2
    with pymupdf.open(out_pdf) as pdf:
        assert len(pdf) == 2
        # Page 1 (300x200 landscape) -> A4 landscape width > height
        assert pdf[0].rect.width > pdf[0].rect.height
        # Page 2 (EXIF rotated 200x400 -> 400x200 landscape) -> landscape
        assert pdf[1].rect.width > pdf[1].rect.height


def test_pdf_to_images_single_vs_zip(tmp_path: Path):
    one_pdf = tmp_path / "single.pdf"
    _make_pdf(one_pdf, 1, "Single")
    out1, mime1 = convert_pdf_to_images(
        one_pdf, tmp_path / "out1", "single", ConversionOptions(image_format="png", dpi=150)
    )
    assert out1.is_file() and out1.suffix == ".png" and mime1 == "image/png"

    three_pdf = tmp_path / "three.pdf"
    _make_pdf(three_pdf, 3, "Multi")
    out3, mime3 = convert_pdf_to_images(
        three_pdf, tmp_path / "out3", "three", ConversionOptions(image_format="png", dpi=150)
    )
    assert out3.is_file() and out3.suffix == ".zip" and mime3 == "application/zip"
    with zipfile.ZipFile(out3, "r") as zf:
        names = sorted(zf.namelist())
        assert names == [
            "three_page_001.png",
            "three_page_002.png",
            "three_page_003.png",
        ]


def test_merge_and_split_pdfs(tmp_path: Path):
    pdf_a = tmp_path / "a.pdf"
    pdf_b = tmp_path / "b.pdf"
    _make_pdf(pdf_a, 2, "DocA")
    _make_pdf(pdf_b, 2, "DocB")

    # Lock pdf_b to verify per-file password unlock during merge
    pdf_b_locked = tmp_path / "b_locked.pdf"
    with pikepdf.open(pdf_b) as p:
        p.save(pdf_b_locked, encryption=pikepdf.Encryption(user="mergepw", owner="own", R=6))

    merged = tmp_path / "merged.pdf"
    with pytest.raises(NeedsPasswordError) as exc:
        merge_pdfs([(pdf_a, None), (pdf_b_locked, None)], merged, passwords=[None, None])
    assert exc.value.file_index == 1

    meta = merge_pdfs(
        [(pdf_a, "1-2"), (pdf_b_locked, "1-2")],
        merged,
        passwords=[None, "mergepw"],
    )
    assert merged.is_file() and meta["page_count"] == 4

    # Split "1-2, 4" -> ZIP with 2 PDFs (2 pages + 1 page)
    split_out, split_mime = split_pdf(
        merged,
        tmp_path / "split_out",
        "merged",
        ConversionOptions(split_mode="ranges", page_range="1-2, 4"),
    )
    assert split_mime == "application/zip"
    with zipfile.ZipFile(split_out, "r") as zf:
        parts = sorted(zf.namelist())
        assert len(parts) == 2
        with pymupdf.open(stream=zf.read(parts[0]), filetype="pdf") as p0:
            assert len(p0) == 2
        with pymupdf.open(stream=zf.read(parts[1]), filetype="pdf") as p1:
            assert len(p1) == 1


def test_compress_pdf_reduces_large_image_pdf_and_guards_tiny_text_pdf(tmp_path: Path):
    big_pdf = tmp_path / "big.pdf"
    _make_high_res_image_pdf(big_pdf)
    big_out = tmp_path / "big_compressed.pdf"
    meta_big = compress_pdf(
        big_pdf,
        big_out,
        ConversionOptions(compression_preset="maximum"),
    )
    assert big_out.is_file()
    assert meta_big["compressed_bytes"] < meta_big["original_bytes"]
    assert meta_big["anti_bloat_kept_original"] is False
    assert meta_big["saved_percent"] > 0

    # Already ultra-compact minimal PDF must trigger anti-bloat guard
    compact_pdf = tmp_path / "compact.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Compact")
    doc.save(compact_pdf, garbage=4, deflate=True, clean=True, use_objstms=1)
    doc.close()
    # Second pass on already-compressed output is guaranteed not to shrink further
    once_out = tmp_path / "once.pdf"
    compress_pdf(compact_pdf, once_out, ConversionOptions(compression_preset="maximum"))
    recomp_out = tmp_path / "compact_recompressed.pdf"
    meta_recomp = compress_pdf(
        once_out,
        recomp_out,
        ConversionOptions(compression_preset="balanced"),
    )
    assert recomp_out.is_file()
    assert meta_recomp["compressed_bytes"] <= meta_recomp["original_bytes"]
    assert meta_recomp["anti_bloat_kept_original"] is True

import io
import zipfile

import msoffcrypto
import pymupdf
import pytest
from docx import Document
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.services.inspector import inspect_file_bytes
from app.services.text_utils import (
    build_rfc5987_content_disposition,
    parse_page_range_groups,
    parse_page_ranges,
    sanitize_disk_filename,
    sanitize_xml_text,
)


def test_sanitize_xml_and_rfc5987_bangla_filename():
    assert sanitize_xml_text("Hello\x00\x0b\x1fWorld\n\t\r!") == "HelloWorld\n\t\r!"
    # Preserve Bangla Unicode cleanly
    bangla = "বার্ষিক প্রতিবেদন ২০২৬"
    assert sanitize_xml_text(bangla + "\x07") == bangla

    hdr = build_rfc5987_content_disposition("বার্ষিক প্রতিবেদন.pdf")
    assert "filename*=" in hdr and "UTF-8''" in hdr
    assert "%E0%A6%AC" in hdr  # UTF-8 percent-encoded Bangla

    safe_disk = sanitize_disk_filename("../../evil\\বার্ষিক প্রতিবেদন?.pdf")
    assert "/" not in safe_disk and "\\" not in safe_disk and ".." not in safe_disk
    assert safe_disk.endswith(".pdf")


def test_parse_page_ranges_valid_and_invalid():
    assert parse_page_ranges("1-3, 5", 6) == [1, 2, 3, 5]
    assert parse_page_ranges("2, 4-6, 4", 6) == [2, 4, 5, 6]
    assert parse_page_range_groups("1-3, 5, 6", 6) == [[1, 2, 3], [5], [6]]

    for bad in ["0-3", "5-2", "1-99", "abc", "", "1--3", "2-", "-3", "1, "]:
        with pytest.raises(ValueError):
            parse_page_ranges(bad, 6)
        with pytest.raises(ValueError):
            parse_page_range_groups(bad, 6)


def test_inspect_rejects_zero_byte_and_misnamed_docx():
    res_empty = inspect_file_bytes(b"", "empty.pdf")
    assert res_empty.is_valid is False
    assert res_empty.error and "empty" in res_empty.error.lower()

    res_fake = inspect_file_bytes(b"plain text disguised as docx", "fake.docx")
    assert res_fake.is_valid is False
    assert res_fake.error is not None

    # Corrupt zip disguised as docx
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("random.txt", "not a docx")
    res_bad_zip = inspect_file_bytes(buf.getvalue(), "bad.docx")
    assert res_bad_zip.is_valid is False


def test_inspect_detects_native_scanned_and_encrypted_pdf():
    # Native PDF
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Quarterly Financial Report 2026 - Revenue Summary " * 4)
    native_bytes = doc.tobytes()
    res_native = inspect_file_bytes(native_bytes, "report.pdf")
    assert res_native.is_valid is True
    assert res_native.detected_format == "pdf"
    assert res_native.pdf_type == "native_text"
    assert res_native.page_count == 1
    assert res_native.is_encrypted is False

    # Encrypted PDF
    enc_buf = io.BytesIO()
    doc.save(enc_buf, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    res_enc = inspect_file_bytes(enc_buf.getvalue(), "locked.pdf")
    assert res_enc.is_valid is True
    assert res_enc.is_encrypted is True
    assert res_enc.encryption_kind == "pdf"

    # Scanned PDF (image only, 0 text chars)
    img = Image.new("RGB", (400, 500), color="white")
    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG")
    scan_doc = pymupdf.open()
    scan_page = scan_doc.new_page(width=400, height=500)
    scan_page.insert_image(scan_page.rect, stream=img_buf.getvalue())
    res_scan = inspect_file_bytes(scan_doc.tobytes(), "scan.pdf")
    assert res_scan.is_valid is True
    assert res_scan.pdf_type == "scanned"
    assert any("ocr" in w.lower() for w in res_scan.warnings)


def test_inspect_detects_valid_and_ole2_encrypted_ooxml_and_legacy_doc():
    # Valid DOCX
    d = Document()
    d.add_heading("Office Memo", level=1)
    d.add_paragraph("Body paragraph")
    d_buf = io.BytesIO()
    d.save(d_buf)
    plain_docx = d_buf.getvalue()

    res_docx = inspect_file_bytes(plain_docx, "memo.docx")
    assert res_docx.is_valid is True
    assert res_docx.detected_format == "docx"
    assert res_docx.is_encrypted is False

    # Encrypt DOCX into OLE2 EncryptedPackage using msoffcrypto
    enc_docx_buf = io.BytesIO()
    office_file = msoffcrypto.OfficeFile(io.BytesIO(plain_docx))
    office_file.encrypt("office123", enc_docx_buf)
    encrypted_docx_bytes = enc_docx_buf.getvalue()

    res_enc_docx = inspect_file_bytes(encrypted_docx_bytes, "secret.docx")
    assert res_enc_docx.is_valid is True
    assert res_enc_docx.detected_format == "docx"
    assert res_enc_docx.is_encrypted is True
    assert res_enc_docx.encryption_kind == "ooxml"

    # Legacy encrypted .doc (same OLE2 encrypted stream named .doc)
    res_legacy_doc = inspect_file_bytes(encrypted_docx_bytes, "legacy_secret.doc")
    assert res_legacy_doc.is_valid is False
    assert res_legacy_doc.is_encrypted is True
    assert res_legacy_doc.encryption_kind == "legacy_office"
    assert res_legacy_doc.unsupported_reason is not None
    assert ".docx" in res_legacy_doc.unsupported_reason


def test_inspect_endpoint_multipart():
    img = Image.new("RGBA", (32, 32), color=(255, 0, 0, 128))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    client = TestClient(app)
    resp = client.post(
        "/api/engine/inspect",
        files=[("files", ("badge.png", buf.getvalue(), "image/png"))],
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["files"]) == 1
    assert data["files"][0]["is_valid"] is True
    assert data["files"][0]["detected_format"] == "png"

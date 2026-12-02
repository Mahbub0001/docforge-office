import io
import json
import os
import time
import zipfile
from pathlib import Path

import pikepdf
import pymupdf
from docx import Document
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation

from app.config import Settings
from app.main import app


def _make_docx_bytes(heading: str = "Quarterly Plan", body: str = "Action item one.") -> bytes:
    d = Document()
    d.add_heading(heading, level=1)
    d.add_paragraph(body)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _make_png_bytes() -> bytes:
    img = Image.new("RGB", (240, 160), color=(29, 78, 216))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_encrypted_pdf_bytes(password: str = "secret123") -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Confidential Unlocked PDF Content")
    raw = doc.tobytes()
    doc.close()
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(raw)) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(user=password, owner="owner", R=6))
    return out.getvalue()


def _wait_for_batch(client: TestClient, batch_id: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/engine/batches/{batch_id}")
        assert resp.status_code == 200
        batch = resp.json()
        if batch["status"] in {"completed", "failed", "partial"} or all(
            j["status"] in {"completed", "failed", "needs_password"} for j in batch["jobs"]
        ):
            return batch
        time.sleep(0.05)
    raise AssertionError(f"Batch {batch_id} did not finish within {timeout}s")


def test_batch_docx_to_pptx_preview_download_and_wipe():
    client = TestClient(app)
    docx_bytes = _make_docx_bytes("Board Briefing", "Revenue grew 22% across regions.")
    manifest = json.dumps(
        {
            "mode": "per_file",
            "items": [
                {
                    "tool_id": "docx_to_pptx",
                    "options": {"slide_mode": "smart_editable", "theme": "corporate_slate"},
                }
            ],
        }
    )
    resp = client.post(
        "/api/engine/batches",
        files=[("files", ("briefing.docx", docx_bytes, "application/octet-stream"))],
        data={"manifest": manifest},
    )
    assert resp.status_code == 200
    batch = resp.json()
    batch_id = batch["batch_id"]
    job_id = batch["jobs"][0]["job_id"]

    done_batch = _wait_for_batch(client, batch_id)
    assert done_batch["status"] == "completed"
    job = done_batch["jobs"][0]
    assert job["status"] == "completed"
    assert job["output_filename"] == "briefing.pptx"
    assert job["has_preview"] is True

    # Preview returns slides_summary
    prev = client.get(f"/api/engine/jobs/{job_id}/preview")
    assert prev.status_code == 200
    prev_body = prev.json()
    assert prev_body["kind"] == "slides_summary"
    assert prev_body["total_pages"] >= 1
    assert len(prev_body["slides"]) >= 1

    # Download valid PPTX with Content-Disposition
    dl = client.get(f"/api/engine/jobs/{job_id}/download")
    assert dl.status_code == 200
    assert "briefing.pptx" in dl.headers.get("content-disposition", "")
    prs = Presentation(io.BytesIO(dl.content))
    assert len(prs.slides) >= 1

    # SSE endpoint emits snapshot cleanly
    with client.stream("GET", f"/api/engine/batches/{batch_id}/events") as sse:
        assert sse.status_code == 200
        first_chunk = next(sse.iter_lines())
        assert "data:" in first_chunk

    # Wipe deletes batch and returns 404 afterward
    wipe = client.delete(f"/api/engine/batches/{batch_id}")
    assert wipe.status_code == 200
    assert client.get(f"/api/engine/batches/{batch_id}").status_code == 404


def test_cross_session_access_and_wipe_forbidden():
    client_a = TestClient(app)
    client_b = TestClient(app)

    # Establish distinct sessions
    client_a.get("/api/engine/capabilities")
    client_b.get("/api/engine/capabilities")

    png_bytes = _make_png_bytes()
    resp = client_a.post(
        "/api/engine/batches",
        files=[("files", ("slide.png", png_bytes, "image/png"))],
        data={"tool_id": "images_to_pdf"},
    )
    assert resp.status_code == 200
    batch_id = resp.json()["batch_id"]
    job_id = resp.json()["jobs"][0]["job_id"]
    _wait_for_batch(client_a, batch_id)

    # Session B must get 403 on every batch/job route
    assert client_b.get(f"/api/engine/batches/{batch_id}").status_code == 403
    assert client_b.get(f"/api/engine/batches/{batch_id}/events").status_code == 403
    assert client_b.get(f"/api/engine/jobs/{job_id}/download").status_code == 403
    assert client_b.get(f"/api/engine/jobs/{job_id}/preview").status_code == 403
    assert client_b.post(f"/api/engine/jobs/{job_id}/unlock", json={"password": "x"}).status_code == 403
    assert client_b.get(f"/api/engine/batches/{batch_id}/download-zip").status_code == 403
    assert client_b.delete(f"/api/engine/batches/{batch_id}").status_code == 403

    # Session A can still wipe
    assert client_a.delete(f"/api/engine/batches/{batch_id}").status_code == 200


def test_batch_zip_deduplicates_colliding_filenames():
    client = TestClient(app)
    png_bytes = _make_png_bytes()
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Report PDF Content")
    pdf_bytes = doc.tobytes()
    doc.close()

    # Both items output "report.pdf" in the same batch!
    manifest = json.dumps(
        {
            "mode": "per_file",
            "items": [
                {"tool_id": "images_to_pdf", "options": {}},
                {"tool_id": "compress_pdf", "options": {"compression_preset": "balanced"}},
            ],
        }
    )
    resp = client.post(
        "/api/engine/batches",
        files=[
            ("files", ("report.png", png_bytes, "image/png")),
            ("files", ("report.pdf", pdf_bytes, "application/pdf")),
        ],
        data={"manifest": manifest},
    )
    assert resp.status_code == 200
    batch_id = resp.json()["batch_id"]
    done = _wait_for_batch(client, batch_id)
    assert done["status"] == "completed"

    zip_resp = client.get(f"/api/engine/batches/{batch_id}/download-zip")
    assert zip_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_resp.content), "r") as zf:
        assert sorted(zf.namelist()) == ["report (2).pdf", "report.pdf"]

    client.delete(f"/api/engine/batches/{batch_id}")


def test_batch_inline_password_unlock_flow():
    client = TestClient(app)
    enc_pdf = _make_encrypted_pdf_bytes("unlock99")
    resp = client.post(
        "/api/engine/batches",
        files=[("files", ("locked.pdf", enc_pdf, "application/pdf"))],
        data={"tool_id": "pdf_to_docx"},
    )
    assert resp.status_code == 200
    batch_id = resp.json()["batch_id"]
    job_id = resp.json()["jobs"][0]["job_id"]

    paused = _wait_for_batch(client, batch_id)
    assert paused["jobs"][0]["status"] == "needs_password"
    assert paused["jobs"][0]["encryption_kind"] == "pdf"

    # Wrong password returns 422
    bad_unlock = client.post(
        f"/api/engine/jobs/{job_id}/unlock",
        json={"password": "wrong"},
    )
    assert bad_unlock.status_code == 422

    # Correct password unlocks and finishes job
    ok_unlock = client.post(
        f"/api/engine/jobs/{job_id}/unlock",
        json={"password": "unlock99"},
    )
    assert ok_unlock.status_code == 200
    done = _wait_for_batch(client, batch_id)
    assert done["jobs"][0]["status"] == "completed"
    dl = client.get(f"/api/engine/jobs/{job_id}/download")
    assert dl.status_code == 200
    opened = Document(io.BytesIO(dl.content))
    assert "Confidential Unlocked PDF Content" in "\n".join(p.text for p in opened.paragraphs)

    client.delete(f"/api/engine/batches/{batch_id}")


def test_ttl_sweeper_cleans_expired_batch_directories(tmp_path: Path):
    from app.services.job_manager import sweep_expired_batches

    settings = Settings(temp_root=str(tmp_path), job_ttl_seconds=60)
    expired_dir = settings.work_dir / "batch_expired"
    fresh_dir = settings.work_dir / "batch_fresh"
    expired_dir.mkdir(parents=True)
    fresh_dir.mkdir(parents=True)
    (expired_dir / "temp.pdf").write_bytes(b"old")
    (fresh_dir / "temp.pdf").write_bytes(b"new")

    old_ts = time.time() - 120
    os.utime(expired_dir, (old_ts, old_ts))

    cleaned = sweep_expired_batches(settings)
    assert cleaned >= 1
    assert not expired_dir.exists()
    assert fresh_dir.exists()


def test_stateless_convert_and_preview_with_encrypted_unlock():
    client = TestClient(app)
    enc_pdf = _make_encrypted_pdf_bytes("stateless77")

    # Missing password -> 422 structured needs_password JSON
    r_missing = client.post(
        "/api/engine/stateless/convert",
        files=[("files", ("secret.pdf", enc_pdf, "application/pdf"))],
        data={"tool_id": "pdf_to_docx", "options": "{}"},
    )
    assert r_missing.status_code == 422
    err = r_missing.json()
    assert err["code"] == "needs_password"
    assert err["encryption_kind"] == "pdf"

    # Valid password -> streams converted DOCX + X-Docforge-Meta header
    r_ok = client.post(
        "/api/engine/stateless/convert",
        files=[("files", ("secret.pdf", enc_pdf, "application/pdf"))],
        data={"tool_id": "pdf_to_docx", "options": "{}", "password": "stateless77"},
    )
    assert r_ok.status_code == 200
    meta = json.loads(r_ok.headers["x-docforge-meta"])
    assert meta["output_filename"] == "secret.docx"
    opened = Document(io.BytesIO(r_ok.content))
    assert "Confidential Unlocked PDF Content" in "\n".join(p.text for p in opened.paragraphs)

    # Stateless preview on PDF returns base64 PNG data_url
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Preview Page One")
    pdf_bytes = doc.tobytes()
    doc.close()
    r_prev = client.post(
        "/api/engine/stateless/preview",
        files=[("file", ("sample.pdf", pdf_bytes, "application/pdf"))],
    )
    assert r_prev.status_code == 200
    pbody = r_prev.json()
    assert pbody["kind"] == "images"
    assert pbody["total_pages"] == 1
    assert pbody["pages"][0]["data_url"].startswith("data:image/png;base64,")

    # Invalid split range returns structured 400 error
    r_bad_split = client.post(
        "/api/engine/stateless/convert",
        files=[("files", ("sample.pdf", pdf_bytes, "application/pdf"))],
        data={
            "tool_id": "split_pdf",
            "options": json.dumps({"split_mode": "ranges", "page_range": "5-2"}),
        },
    )
    assert r_bad_split.status_code == 400
    assert r_bad_split.json()["code"] == "conversion_error"


def test_batch_ooxml_encrypted_docx_unlock_flow():
    import msoffcrypto

    client = TestClient(app)
    plain_docx = _make_docx_bytes("Encrypted DOCX", "Unlocked via batch endpoint.")
    enc_buf = io.BytesIO()
    msoffcrypto.OfficeFile(io.BytesIO(plain_docx)).encrypt("docxpass", enc_buf)

    resp = client.post(
        "/api/engine/batches",
        files=[("files", ("secret.docx", enc_buf.getvalue(), "application/octet-stream"))],
        data={"tool_id": "docx_to_pptx"},
    )
    assert resp.status_code == 200
    batch_id = resp.json()["batch_id"]
    job_id = resp.json()["jobs"][0]["job_id"]

    paused = _wait_for_batch(client, batch_id)
    assert paused["jobs"][0]["status"] == "needs_password"
    assert paused["jobs"][0]["encryption_kind"] == "ooxml"

    bad = client.post(f"/api/engine/jobs/{job_id}/unlock", json={"password": "wrong"})
    assert bad.status_code == 422

    ok = client.post(f"/api/engine/jobs/{job_id}/unlock", json={"password": "docxpass"})
    assert ok.status_code == 200
    done = _wait_for_batch(client, batch_id)
    assert done["jobs"][0]["status"] == "completed"
    dl = client.get(f"/api/engine/jobs/{job_id}/download")
    assert dl.status_code == 200
    prs = Presentation(io.BytesIO(dl.content))
    assert len(prs.slides) >= 1

    client.delete(f"/api/engine/batches/{batch_id}")

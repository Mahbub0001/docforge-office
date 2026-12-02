from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.services.session import parse_signed_session, sign_session_id


def test_session_cookie_roundtrip_and_tamper_rejection():
    settings = Settings(session_secret="test-secret-key")
    token = sign_session_id("sess-123", settings.session_secret)
    assert parse_signed_session(token, settings.session_secret) == "sess-123"
    assert parse_signed_session(token + "tamper", settings.session_secret) is None
    assert parse_signed_session("invalid-no-dot", settings.session_secret) is None
    assert parse_signed_session("", settings.session_secret) is None


def test_settings_storage_mode_resolution(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN", raising=False)
    s_local = Settings()
    assert s_local.resolved_storage_mode == "local"

    monkeypatch.setenv("VERCEL", "1")
    s_stateless = Settings()
    assert s_stateless.resolved_storage_mode == "stateless_direct"

    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", "vercel_blob_rw_test")
    s_blob = Settings()
    assert s_blob.resolved_storage_mode == "vercel_blob"


def test_health_and_capabilities_endpoints():
    client = TestClient(app)
    r_health = client.get("/api/engine/health")
    assert r_health.status_code == 200
    health = r_health.json()
    assert health["status"] == "ok"

    r_cap = client.get("/api/engine/capabilities")
    assert r_cap.status_code == 200
    body = r_cap.json()
    assert body["max_file_mb"] == 100
    assert body["max_batch_mb"] == 300
    assert body["storage_mode"] in {"local", "vercel_blob", "stateless_direct"}
    assert "engines" in body and "ocr" in body
    assert set(["word_com", "ppt_com", "excel_com", "libreoffice"]).issubset(
        body["engines"].keys()
    )
    assert set(["rapidocr", "tesseract_eng", "tesseract_ben"]).issubset(body["ocr"].keys())
    assert "df_session" in r_cap.cookies

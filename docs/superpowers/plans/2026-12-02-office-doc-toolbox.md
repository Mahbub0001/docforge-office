# DocForge Office Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` (or `/swarm` coordinator) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build DocForge Office, a high-fidelity dual-runtime (Vercel Web + Electron Desktop via GitHub Actions) office document conversion and PDF utility toolbox with a Next.js App Router UI and a `uv`-managed FastAPI conversion engine.

**Architecture:** Modular monorepo (`apps/web`, `apps/api`, `apps/desktop`) where browser traffic targets `/api/engine/*` (proxied locally/in Electron to a `127.0.0.1` FastAPI sidecar, and rewritten via Vercel Services on Vercel to a containerized FastAPI service with LibreOffice + Tesseract `ben+eng` + Noto Bangla fonts). Windows desktop mode uses a serialized single-thread STA COM worker for MS Office (`WINWORD.EXE`, `POWERPNT.EXE`, `EXCEL.EXE`) with isolated headless LibreOffice fallback, while Vercel Web uses Private Vercel Blob (`@vercel/blob`) for `>4 MB` uploads and stateless cross-instance persistence (plus a stateless `<=4 MB` direct fallback when Blob is absent).

**Tech Stack:** Next.js 16 (App Router, TypeScript, Tailwind CSS, `lucide-react`, `@vercel/blob`, `jszip`), FastAPI + Python 3.14 (`uv`), `pymupdf`, `pdf2docx`, `python-docx`, `python-pptx`, `pywin32`, `pypdf`, `pikepdf`, `pillow`, `img2pdf`, `rapidocr-onnxruntime`, `pytesseract`, `msoffcrypto-tool`, `openpyxl`, Electron + `electron-builder`, GitHub Actions.

**Spec:** [2026-12-02-office-doc-toolbox-design.md](file:///e:/Projects/web%20projects/desktop-tool/docs/superpowers/specs/2026-12-02-office-doc-toolbox-design.md)

## Global Constraints

- Manage all Python dependencies strictly via `uv` (`pyproject.toml` and `uv.lock`); never invoke `pip`.
- Support Python `3.14` in `apps/api` and Node.js `24` LTS in `apps/web` / `apps/desktop`.
- Never use `export const runtime = 'edge'` in Next.js routes; use the default Node.js runtime.
- Bound Vercel direct function request bodies below `4.5 MB`; route web uploads `>4 MB` through `@vercel/blob/client` and block `>4 MB` upfront in UI when `storage_mode === 'stateless_direct'`.
- Serialize all Windows MS Office COM automation inside one dedicated single-threaded STA executor (`max_workers=1`) with `pythoncom.CoInitialize()`, `DisplayAlerts=False`, and `DOCFORGE_COM_TIMEOUT_SECONDS=120`.
- Run headless LibreOffice (`soffice`) with an isolated `-env:UserInstallation=file:///<job_temp_profile>` per invocation.
- Default limits: `DOCFORGE_MAX_FILE_MB=100`, `DOCFORGE_MAX_BATCH_MB=300`, `DOCFORGE_JOB_TTL_SECONDS=1200`.
- Preserve UTF-8 / Bangla filenames via RFC 5987 `Content-Disposition` (`filename*=UTF-8''...`) and sanitize internal disk paths (`Path(name).name` + allowlist).
- Isolate batches, previews, downloads, and `Wipe` requests by an HMAC-signed anonymous `HttpOnly` cookie (`df_session`).
- Typography: `Lexend` (`500`–`700`) headings + `Source Sans 3` (`400`–`600`, `tabular-nums` for numbers); Precision Paper & Ink light-first palette (`#F6F7F9` canvas, `#FFFFFF` surface, `#0F172A` ink, `#1D4ED8` cobalt accent) + dark mode toggle (`#0D1117` canvas); `lucide-react` SVG icons only (no emoji icons); WCAG 2.2 AA (`4.5:1` contrast, `>=44px` targets, visible `2px` focus rings, `Move Up`/`Move Down` buttons alongside drag handles, `prefers-reduced-motion`).
- Vercel cron schedule must be Hobby-compatible (`"0 0 * * *"`), paired with opportunistic expired-blob cleanup inside Next.js `after()`.

## Review Focus

1. **Corrupted, zero-byte, misnamed, or OLE2-encrypted Office files:** A zero-byte file, text file renamed to `.docx`, or OLE2 `EncryptedPackage` `.docx` must fail cleanly at `/api/engine/inspect` or enter `needs_password` (`encryption_kind="ooxml"`) without crashing `zipfile` or hanging MS Word COM (pinned in Task 2 & Task 3).
2. **XML-illegal control characters & Bangla UTF-8 surrogates in `PDF → DOCX` / `DOCX → PPTX`:** PDFs yielding `\x00`–`\x1f` control glyphs or Bangla text must be sanitized before XML serialization so Word/PowerPoint opens outputs cleanly without corruption warnings (pinned in Task 2 & Task 4).
3. **Oversized tables and unheaded long documents in `DOCX → PPTX`:** A 1,200-word document without `Heading 2` splits or a 25-row table must auto-paginate into `"<Title> (cont.)"` slides and repeat table headers across split slides without overflowing slide bounds (pinned in Task 5).
4. **Malformed split ranges, already-compact PDFs, and duplicate filenames in ZIP exports:** Invalid ranges (`0-99`, `5-2`, `abc`) must return structured validation errors; `Compress PDF` anti-bloat guard must return original bytes when recompression grows size; batch ZIP export of `report.docx` + `report.pdf` → PDF must deduplicate into `report.pdf` and `report (2).pdf` (pinned in Task 2, Task 6 & Task 7).
5. **Vercel 4.5 MB client upload guard & cross-session isolation:** `stateless_direct` mode must reject `>4 MB` uploads before transfer with an actionable message; accessing or `DELETE`-wiping another browser session's `batch_id` must return `403` (pinned in Task 7 & Task 8).

---

### Task 1: Backend Foundation, Config, Capabilities & Session Security (`apps/api`)

**Files:**
- Create: `apps/api/pyproject.toml`
- Create: `apps/api/app/__init__.py`
- Create: `apps/api/app/config.py`
- Create: `apps/api/app/models/__init__.py`
- Create: `apps/api/app/models/schemas.py`
- Create: `apps/api/app/services/__init__.py`
- Create: `apps/api/app/services/capabilities.py`
- Create: `apps/api/app/services/session.py`
- Create: `apps/api/app/routers/__init__.py`
- Create: `apps/api/app/routers/health.py`
- Create: `apps/api/app/main.py`
- Test: `apps/api/tests/test_capabilities_and_session.py`

**Interfaces:**
- Produces:
  - `Settings` (`get_settings() -> Settings`) in `app/config.py`
  - `CapabilitiesResponse`, `JobStatus`, `ToolId`, `ConversionOptions`, `InspectFileResult`, `JobRecord`, `BatchRecord` in `app/models/schemas.py`
  - `detect_capabilities(settings: Settings) -> CapabilitiesResponse` in `app/services/capabilities.py`
  - `get_or_create_session_id(request: Request, response: Response, settings: Settings) -> str` and `verify_session_id(request: Request, settings: Settings) -> str | None` in `app/services/session.py`
  - `create_app() -> FastAPI` and `app` in `app/main.py`

- [ ] **Step 1: Initialize `uv` project and `pyproject.toml`**

Create `apps/api/pyproject.toml` targeting `requires-python = ">=3.12"` with dependencies (`fastapi`, `uvicorn[standard]`, `python-multipart`, `pydantic-settings`, `pymupdf`, `pdf2docx`, `python-docx`, `python-pptx`, `pypdf`, `pikepdf`, `pillow`, `img2pdf`, `rapidocr-onnxruntime`, `onnxruntime`, `openpyxl`, `msoffcrypto-tool`, `pytesseract`, `httpx`, `pywin32; sys_platform == 'win32'`) and dev dependencies (`pytest`, `pytest-asyncio`, `ruff`). Run `uv sync` in `apps/api` to generate `uv.lock`.

- [ ] **Step 2: Write the failing tests for settings, capabilities, health, and HMAC session cookies**

```python
# apps/api/tests/test_capabilities_and_session.py
from fastapi.testclient import TestClient
from app.main import app
from app.config import Settings
from app.services.session import sign_session_id, parse_signed_session

def test_session_cookie_roundtrip_and_tamper_rejection():
    settings = Settings(session_secret="test-secret-key")
    token = sign_session_id("sess-123", settings.session_secret)
    assert parse_signed_session(token, settings.session_secret) == "sess-123"
    assert parse_signed_session(token + "tamper", settings.session_secret) is None

def test_health_and_capabilities_endpoints():
    client = TestClient(app)
    r_health = client.get("/api/engine/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_cap = client.get("/api/engine/capabilities")
    assert r_cap.status_code == 200
    body = r_cap.json()
    assert body["max_file_mb"] == 100
    assert body["max_batch_mb"] == 300
    assert body["storage_mode"] in {"local", "vercel_blob", "stateless_direct"}
    assert "engines" in body and "ocr" in body
    assert "df_session" in r_cap.cookies
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/test_capabilities_and_session.py -v` (in `apps/api`)
Expected: FAIL with `ModuleNotFoundError: No module named 'app'`

- [ ] **Step 4: Implement `config.py`, `schemas.py`, `capabilities.py`, `session.py`, `health.py`, and `main.py`**

Implement:
- `Settings(BaseSettings)` with `env_prefix="DOCFORGE_"`, auto-resolving `storage_mode` (`local` unless `VERCEL=1`; on Vercel `vercel_blob` if `BLOB_READ_WRITE_TOKEN` env present else `stateless_direct`), ephemeral `session_secret` fallback generated once per process if unset (`DOCFORGE_SESSION_SECRET`), `max_file_mb=100`, `max_batch_mb=300`, `job_ttl_seconds=1200`, `com_timeout_seconds=120`.
- `capabilities.py`: probes `win32com` + `WINWORD.EXE` / `POWERPNT.EXE` / `EXCEL.EXE` paths on Windows, `shutil.which("soffice")` (plus standard LibreOffice install paths), `rapidocr_onnxruntime`, and `pytesseract` + `tesseract --list-langs` for `eng` / `ben`.
- `session.py`: HMAC-SHA256 signed `df_session` `HttpOnly`, `SameSite=Lax` cookie helper.
- `main.py`: mounts `/api/engine` router prefix cleanly (and registers lifespan for Task 7's background TTL sweeper hook).

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_capabilities_and_session.py -v`
Expected: PASS

- [ ] **Step 6: Commit Task 1**

```bash
git init   # only if repo not initialized yet
git add apps/api/pyproject.toml apps/api/uv.lock apps/api/app apps/api/tests/test_capabilities_and_session.py
git commit -m "feat(api): initialize uv FastAPI service with capabilities and signed session cookies"
```

---

### Task 2: Pre-Flight File Inspector & Sanitization Utilities (`apps/api`)

**Files:**
- Create: `apps/api/app/services/text_utils.py`
- Create: `apps/api/app/services/inspector.py`
- Create: `apps/api/app/routers/inspect.py`
- Modify: `apps/api/app/main.py` (register `inspect` router)
- Test: `apps/api/tests/test_inspector.py`

**Interfaces:**
- Consumes: `Settings`, `InspectFileResult` from Task 1
- Produces:
  - `sanitize_xml_text(text: str) -> str`
  - `sanitize_disk_filename(filename: str) -> str`
  - `build_rfc5987_content_disposition(filename: str) -> str`
  - `parse_page_ranges(spec: str, total_pages: int) -> list[int]` (returns 1-indexed sorted unique or ordered list; raises `ValueError` with explicit user message on invalid/out-of-bounds ranges)
  - `inspect_file_bytes(data: bytes, filename: str) -> InspectFileResult`
  - `POST /api/engine/inspect` (accepts multipart files or JSON `{ files: [{ url, filename }] }` when `url` is supplied)

- [ ] **Step 1: Write the failing tests covering inspector, sanitization, and Review Focus edge cases**

```python
# apps/api/tests/test_inspector.py
import io, zipfile
import fitz, pytest
from docx import Document
from app.services.text_utils import sanitize_xml_text, parse_page_ranges, build_rfc5987_content_disposition
from app.services.inspector import inspect_file_bytes

def test_sanitize_xml_and_rfc5987_bangla_filename():
    assert sanitize_xml_text("Hello\x00\x0bWorld\n\t!") == "HelloWorld\n\t!"
    hdr = build_rfc5987_content_disposition("বার্ষিক প্রতিবেদন.pdf")
    assert "filename*=" in hdr and "UTF-8''" in hdr

def test_parse_page_ranges_valid_and_invalid():
    assert parse_page_ranges("1-3, 5", 6) == [1, 2, 3, 5]
    for bad in ["0-3", "5-2", "1-99", "abc", ""]:
        with pytest.raises(ValueError):
            parse_page_ranges(bad, 6)

def test_inspect_rejects_zero_byte_and_misnamed_docx():
    res_empty = inspect_file_bytes(b"", "empty.pdf")
    assert res_empty.is_valid is False and "empty" in res_empty.error.lower()

    res_fake = inspect_file_bytes(b"plain text disguised as docx", "fake.docx")
    assert res_fake.is_valid is False

def test_inspect_detects_ole2_encrypted_ooxml_and_scanned_vs_native_pdf():
    # Valid native PDF
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Quarterly Financial Report 2026 — Revenue Summary " * 4)
    native_bytes = doc.tobytes()
    res_native = inspect_file_bytes(native_bytes, "report.pdf")
    assert res_native.is_valid and res_native.pdf_type == "native_text" and res_native.page_count == 1

    # Encrypted PDF
    doc.save(buf := io.BytesIO(), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    res_enc = inspect_file_bytes(buf.getvalue(), "locked.pdf")
    assert res_enc.is_valid and res_enc.is_encrypted and res_enc.encryption_kind == "pdf"

    # Valid DOCX
    d = Document()
    d.add_heading("Office Memo", level=1)
    d.add_paragraph("Body paragraph")
    d.save(d_buf := io.BytesIO())
    res_docx = inspect_file_bytes(d_buf.getvalue(), "memo.docx")
    assert res_docx.is_valid and res_docx.detected_format == "docx"
```

Include test for OLE2 `EncryptedPackage` detection using an OLE2 header + `EncryptedPackage` directory fixture (or `msoffcrypto` generated encrypted stream) asserting `is_encrypted=True, encryption_kind="ooxml"`, and legacy encrypted `.doc` rejected cleanly with `unsupported_reason`.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_inspector.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `text_utils.py`, `inspector.py`, and `routers/inspect.py`**

Ensure `inspector.py`:
- Rejects zero-byte files cleanly.
- Checks magic bytes: `%PDF-`, ZIP (`PK\x03\x04`) with required OOXML member paths (`word/document.xml`, `ppt/presentation.xml`, `xl/workbook.xml`), OLE2 (`\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1`) tested via `msoffcrypto.OfficeFile(io.BytesIO(data))` to distinguish encrypted OOXML (`is_encrypted() == True` -> `encryption_kind="ooxml"` when format is `.docx`/`.xlsx`/`.pptx`, or legacy rejection for `.doc`/`.xls`/`.ppt`), and Pillow image verification (`Image.open(...).verify()`).
- Classifies unencrypted PDFs via PyMuPDF (`chars_per_page < 20` and image count > 0 -> `scanned`, mixed -> `hybrid`, else `native_text`).
- Wires `POST /api/engine/inspect` for multipart uploads (enforcing `max_file_mb`) and JSON URL inspection.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_inspector.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 2**

```bash
git add apps/api/app/services/text_utils.py apps/api/app/services/inspector.py apps/api/app/routers/inspect.py apps/api/app/main.py apps/api/tests/test_inspector.py
git commit -m "feat(api): add pre-flight file inspector, range parser, and OLE2 encryption detection"
```

---

### Task 3: Hybrid Office-to-PDF Engine (`com_worker.py` + `office_to_pdf.py`)

**Files:**
- Create: `apps/api/app/services/com_worker.py`
- Create: `apps/api/app/services/converters/__init__.py`
- Create: `apps/api/app/services/converters/office_to_pdf.py`
- Test: `apps/api/tests/test_office_to_pdf.py`

**Interfaces:**
- Consumes: `CapabilitiesResponse`, `Settings`, `ConversionOptions` from Task 1
- Produces:
  - `COMWorkerPool` (`run_com_task(fn, timeout_seconds: int)`) in `app/services/com_worker.py`
  - `NeedsPasswordError(Exception)` (with `encryption_kind: str`, `message: str`)
  - `convert_office_to_pdf(input_path: Path, output_path: Path, source_format: str, options: ConversionOptions, capabilities: CapabilitiesResponse, settings: Settings) -> dict`

- [ ] **Step 1: Write failing tests for Office-to-PDF conversion, OOXML decrypt, Excel auto-landscape, and Bangla UTF-8 preservation**

Test cases in `apps/api/tests/test_office_to_pdf.py`:
- `test_docx_to_pdf_preserves_bangla_and_headings`: creates `.docx` with English + Bangla (`"বার্ষিক আর্থিক প্রতিবেদন ২০২৬"`), converts to `.pdf` (using installed MS Word COM on Windows or LibreOffice in Docker; cleanly checks if neither Word nor `soffice` exists by testing pure-error vs integration), validates PDF header, `page_count >= 1`, and extracted text contains expected English/Unicode content when COM/soffice runs.
- `test_xlsx_to_pdf_wide_sheet_auto_landscape`: creates 8-column `.xlsx`, converts to `.pdf`, verifies landscape page width > height.
- `test_encrypted_ooxml_requires_password_and_unlocks`: encrypts a `.docx` stream with `msoffcrypto` (`password="office123"`), asserts calling `convert_office_to_pdf` with no password raises `NeedsPasswordError(encryption_kind="ooxml")`, wrong password raises `NeedsPasswordError`, and `"office123"` decrypts and produces a valid PDF!
- `test_libreoffice_isolated_profile_flag_generation`: unit tests the command builder verifying `-env:UserInstallation=file:///...` is unique per invocation.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_office_to_pdf.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `com_worker.py` and `office_to_pdf.py`**

Key implementation rules:
- `com_worker.py`: single-thread `ThreadPoolExecutor(max_workers=1)` running `pythoncom.CoInitialize()` / `CoUninitialize()` in `try/finally`, tracking active task with timeout watchdog (`DOCFORGE_COM_TIMEOUT_SECONDS`), cleanly closing documents/workbooks/presentations and quitting COM instances on exception.
- `office_to_pdf.py`:
  - First runs OOXML encryption check via `msoffcrypto.OfficeFile`. If encrypted: if no password -> raise `NeedsPasswordError("ooxml", "Password required to unlock Office file")`; else decrypt into temporary unencrypted `.docx`/`.xlsx`/`.pptx` in job dir before opening in Word/Excel/PowerPoint/LibreOffice (bad password raises `NeedsPasswordError("ooxml", "Incorrect password")`).
  - Routes `docx`/`doc` → Word COM (`ExportAsFixedFormat` / `SaveAs2` FileFormat=17, hiding revisions if `not options.include_comments`), `pptx`/`ppt` → PowerPoint COM (`ExportAsFixedFormat` or `SaveAs` 32 with hidden slides/notes options), `xlsx`/`xls` → Excel COM (computes used range column count; applies `FitToPagesWide=1`, `FitToPagesTall=False`, `Orientation=2` landscape when `auto` and columns > 6, exports via `ExportAsFixedFormat(0, ...)`).
  - Fallback when COM unavailable (Linux/Docker or Office missing): spawns `soffice --headless --norestore -env:UserInstallation=file:///<temp_profile>` and cleans temp profile directory.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_office_to_pdf.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 3**

```bash
git add apps/api/app/services/com_worker.py apps/api/app/services/converters/__init__.py apps/api/app/services/converters/office_to_pdf.py apps/api/tests/test_office_to_pdf.py
git commit -m "feat(api): add serialized Windows COM worker and hybrid Office-to-PDF converter"
```

---

### Task 4: Hybrid OCR Service & `PDF → DOCX` Converter (`ocr_service.py` + `pdf_to_docx.py`)

**Files:**
- Create: `apps/api/app/services/ocr_service.py`
- Create: `apps/api/app/services/converters/pdf_to_docx.py`
- Test: `apps/api/tests/test_pdf_to_docx.py`

**Interfaces:**
- Consumes: `NeedsPasswordError` from Task 3, `sanitize_xml_text`, `parse_page_ranges` from Task 2, `CapabilitiesResponse`, `ConversionOptions` from Task 1
- Produces:
  - `OcrLine`, `OcrPageResult` dataclasses and `run_ocr_on_image(image_bytes: bytes, language: str, capabilities: CapabilitiesResponse) -> OcrPageResult` in `app/services/ocr_service.py`
  - `unlock_pdf(input_path: Path, output_path: Path, password: str | None) -> Path`
  - `convert_pdf_to_docx(input_path: Path, output_path: Path, options: ConversionOptions, capabilities: CapabilitiesResponse) -> dict`

- [ ] **Step 1: Write failing tests for PDF unlock, `PDF → DOCX` conversion, XML sanitization, and scanned OCR**

Test cases in `apps/api/tests/test_pdf_to_docx.py`:
- `test_native_pdf_with_control_chars_converts_to_valid_docx`: builds PDF containing headings, multi-line text, and `\x00`/`\x0b` control chars injected via text simulation / post-sanitizer check, converts to `.docx`, opens output cleanly with `python-docx`, verifies text preserved and zero XML control chars remain.
- `test_encrypted_pdf_needs_password_then_unlocks`: encrypts PDF with `user_pw="pdfpass"`, verifies missing/wrong password raises `NeedsPasswordError(encryption_kind="pdf")`, and valid `"pdfpass"` succeeds.
- `test_scanned_pdf_with_ocr_enabled_and_disabled`: renders crisp English text `"INVOICE TOTAL 4500 USD"` onto a PNG, embeds it as an image-only PDF page (`0` text chars):
  - With `ocr_enabled=False`: produces valid `.docx` containing embedded page image + warning `"Converted as page images (OCR disabled)"`.
  - With `ocr_enabled=True, ocr_language="eng"`: uses `RapidOCR` (or Tesseract) and produces `.docx` containing `"INVOICE"` / `"4500"` as real editable paragraph text!
- `test_bangla_ocr_without_tesseract_gives_clear_error_or_fallback`: unit tests `ocr_service` when `language="ben+eng"` and `tesseract_ben=False` so it returns an explicit actionable error rather than returning gibberish.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_pdf_to_docx.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `ocr_service.py` and `pdf_to_docx.py`**

- `ocr_service.py`: caches lazy-initialized `RapidOCR()` singleton; routes `eng` to `RapidOCR` (or `pytesseract` if preferred), `ben+eng` to `pytesseract.image_to_data(..., lang="ben+eng", output_type=Output.DICT)` grouped into ordered `OcrLine(text, bbox=(x0,y0,x1,y1), confidence)`.
- `pdf_to_docx.py`: unlocks via `pikepdf.open(input_path, password=...)` raising `NeedsPasswordError`; slices pages if `options.page_range` given; inspects scanned vs native pages via PyMuPDF; runs `pdf2docx.Converter` on native pages (with thread/timeout safety) and `ocr_service` on scanned pages when `ocr_enabled=True`; runs XML control-char cleanup across all runs/table cells in output `.docx` via `sanitize_xml_text`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_pdf_to_docx.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 4**

```bash
git add apps/api/app/services/ocr_service.py apps/api/app/services/converters/pdf_to_docx.py apps/api/tests/test_pdf_to_docx.py
git commit -m "feat(api): add Hybrid OCR service and resilient PDF-to-DOCX converter"
```

---

### Task 5: Dual-Mode `DOCX → PPTX` & `PDF → PPTX` Engines (`doc_to_pptx.py` + `pdf_to_pptx.py`)

**Files:**
- Create: `apps/api/app/services/converters/doc_to_pptx.py`
- Create: `apps/api/app/services/converters/pdf_to_pptx.py`
- Test: `apps/api/tests/test_doc_and_pdf_to_pptx.py`

**Interfaces:**
- Consumes: `convert_office_to_pdf` (Task 3), `run_ocr_on_image` / `unlock_pdf` (Task 4), `sanitize_xml_text` (Task 2), `ConversionOptions` (Task 1)
- Produces:
  - `convert_docx_to_pptx(input_path: Path, output_path: Path, options: ConversionOptions, capabilities: CapabilitiesResponse, settings: Settings) -> dict` (returns `slide_count`, `mode`, `warnings`, `outline_summary`)
  - `convert_pdf_to_pptx(input_path: Path, output_path: Path, options: ConversionOptions, capabilities: CapabilitiesResponse) -> dict`

- [ ] **Step 1: Write failing tests for smart slide pagination, table header splitting, 2-col image layout, exact visual toggle, and `PDF → PPTX` OCR**

Test cases in `apps/api/tests/test_doc_and_pdf_to_pptx.py`:
- `test_docx_to_pptx_smart_editable_overflow_and_tables`: builds `.docx` with `Heading 1`, `Heading 2`, 1,200-word unheaded body section, a 25-row × 4-column table, and an embedded 300×200 PNG image. Converts with `slide_mode="smart_editable", theme="executive_navy", aspect_ratio="16:9"`. Asserts:
  - Multiple continuation slides created (`"(cont.)"` in slide titles for overflowed body and split table).
  - Native PowerPoint table shapes exist across split table slides, each <= 9 rows (1 header + <= 8 data rows), with header row text repeated on continuation table slides!
  - Embedded picture shape exists without overlap error.
  - Slide dimensions match 16:9 (`13.333 in × 7.5 in`).
- `test_docx_to_pptx_exact_visual_mode`: verifies `slide_mode="exact_visual"` produces a slide per PDF page with a full-slide picture shape (mocking/using `office_to_pdf`).
- `test_pdf_to_pptx_native_and_scanned_ocr`: converts native multi-block PDF (`smart_editable`) verifying editable text shapes; converts scanned image PDF with `ocr_enabled=True` verifying OCR text boxes appear on the generated slide, and with `ocr_enabled=False` produces clean visual slide + warning.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_doc_and_pdf_to_pptx.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `doc_to_pptx.py` and `pdf_to_pptx.py`**

Key design points:
- `doc_to_pptx.py`: Define 3 theme palettes (`corporate_slate`, `executive_navy`, `minimal_daylight` matching Precision Paper & Ink accents). Walk `doc.element.body` children in XML order (`p` vs `tbl`), extract inline `a:blip` images via `doc.part.related_parts`, estimate wrapped visual lines per paragraph using line-width budget, split overflow into continuation slides, split tables into 8-row chunks repeating `rows[0]`, and render clean slide header bars + subtle slide numbers. For `exact_visual`: call `convert_office_to_pdf` to temp PDF, render `200 DPI` PNG pages via PyMuPDF, center full-bleed onto blank slides.
- `pdf_to_pptx.py`: Support encrypted PDF unlock via `unlock_pdf`; for `smart_editable`, check per-page text density—native pages extract blocks/headings (`page.get_text("dict")`) + images; scanned pages with `ocr_enabled=True` cluster `OcrLine` boxes into vertical text paragraphs placed at scaled slide coordinates; `exact_visual` embeds `200 DPI` page PNGs.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_doc_and_pdf_to_pptx.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 5**

```bash
git add apps/api/app/services/converters/doc_to_pptx.py apps/api/app/services/converters/pdf_to_pptx.py apps/api/tests/test_doc_and_pdf_to_pptx.py
git commit -m "feat(api): add smart editable and visual-exact DOCX/PDF-to-PPTX converters"
```

---

### Task 6: `Images ↔ PDF` & PDF Utilities (`images_pdf.py` + `pdf_ops.py`)

**Files:**
- Create: `apps/api/app/services/converters/images_pdf.py`
- Create: `apps/api/app/services/converters/pdf_ops.py`
- Test: `apps/api/tests/test_images_and_pdf_ops.py`

**Interfaces:**
- Consumes: `parse_page_ranges` (Task 2), `unlock_pdf` / `NeedsPasswordError` (Task 3/4), `ConversionOptions` (Task 1)
- Produces:
  - `convert_images_to_pdf(image_paths: list[Path], output_path: Path, options: ConversionOptions) -> dict`
  - `convert_pdf_to_images(input_path: Path, output_dir: Path, stem: str, options: ConversionOptions) -> tuple[Path, str]` (returns single `.png`/`.jpg` path for 1 page or `.zip` path for multi-page + media type)
  - `merge_pdfs(items: list[tuple[Path, str | None]], output_path: Path, passwords: list[str | None] | None = None) -> dict`
  - `split_pdf(input_path: Path, output_dir: Path, stem: str, options: ConversionOptions) -> tuple[Path, str]`
  - `compress_pdf(input_path: Path, output_path: Path, options: ConversionOptions) -> dict` (includes `original_bytes`, `compressed_bytes`, `saved_percent`, `anti_bloat_kept_original`)

- [ ] **Step 1: Write failing tests for EXIF/alpha images, PDF->Images, Merge, Split, and Compress anti-bloat**

Test cases in `apps/api/tests/test_images_and_pdf_ops.py`:
- `test_images_to_pdf_exif_and_rgba_transparency`: creates an RGBA PNG with transparent margin + EXIF-tagged rotated JPEG, converts to A4 PDF, verifies output has 2 pages and valid PDF bytes.
- `test_pdf_to_images_single_vs_zip`: 1-page PDF returns single PNG; 3-page PDF returns valid `.zip` containing 3 zero-padded PNGs (`_page_001.png`..`003.png`).
- `test_merge_and_split_pdfs`: merges two 2-page PDFs into 4-page PDF (including range `"1-2"`), then splits `"1-2, 4"` into ZIP of 2 PDFs (2 pages + 1 page).
- `test_compress_pdf_reduces_large_image_pdf_and_guards_tiny_text_pdf`: compresses a high-res image PDF asserting `compressed_bytes < original_bytes`; compresses an already-tiny text-only PDF asserting `anti_bloat_kept_original is True` and output size `<= original_bytes`.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_images_and_pdf_ops.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `images_pdf.py` and `pdf_ops.py`**

Implement EXIF transpose + RGBA flattening onto `#FFFFFF`, A4/Letter/Fit layout sizing via `img2pdf` / Pillow, PyMuPDF DPI rendering, `pikepdf` merge/split with outline preservation, and `compress_pdf` downsampling large raster images inside PDF streams + `pikepdf` `recompress_flate` + anti-bloat original-file fallback.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_images_and_pdf_ops.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 6**

```bash
git add apps/api/app/services/converters/images_pdf.py apps/api/app/services/converters/pdf_ops.py apps/api/tests/test_images_and_pdf_ops.py
git commit -m "feat(api): add Images-PDF, Merge, Split, and anti-bloat Compress PDF engines"
```

---

### Task 7: Job Manager, Preview Generator, TTL Auto-Wipe & API Routers (`apps/api`)

**Files:**
- Create: `apps/api/app/services/preview.py`
- Create: `apps/api/app/services/job_manager.py`
- Create: `apps/api/app/routers/jobs.py`
- Create: `apps/api/app/routers/stateless.py`
- Modify: `apps/api/app/main.py` (register routers + start/stop TTL background sweeper in FastAPI lifespan)
- Test: `apps/api/tests/test_jobs_and_stateless_api.py`

**Interfaces:**
- Consumes: All converters from Tasks 3–6, `inspector` (Task 2), `session` & `capabilities` (Task 1)
- Produces:
  - Local/Desktop batch endpoints:
    - `POST /api/engine/batches`
    - `POST /api/engine/jobs/{job_id}/unlock`
    - `GET /api/engine/batches/{batch_id}`
    - `GET /api/engine/batches/{batch_id}/events` (SSE)
    - `GET /api/engine/jobs/{job_id}/preview` + `GET /api/engine/jobs/{job_id}/preview/page/{page_num}`
    - `GET /api/engine/jobs/{job_id}/download`
    - `GET /api/engine/batches/{batch_id}/download-zip`
    - `DELETE /api/engine/batches/{batch_id}`
  - Vercel Stateless endpoints (for single-request Vercel Web execution):
    - `POST /api/engine/stateless/convert` (multipart direct `<=4 MB` OR JSON `{ files: [{ url, filename }], tool_id, options, passwords }`; streams converted bytes + `X-Docforge-Meta` JSON header OR multipart/JSON package with preview thumbnails!)
    - `POST /api/engine/stateless/preview` (renders preview PNGs/summary from a file URL or direct small upload)

- [ ] **Step 1: Write failing API integration tests (including Review Focus cross-session isolation, ZIP collision deduplication, and TTL sweeper)**

Test cases in `apps/api/tests/test_jobs_and_stateless_api.py`:
- `test_batch_docx_to_pptx_preview_download_and_wipe`: uploads `.docx` to `POST /api/engine/batches`, waits for completion, verifies `GET /api/engine/jobs/{id}/preview` returns `slides_summary` or `images` preview, downloads `.pptx` with valid `Content-Disposition`, then calls `DELETE /api/engine/batches/{id}` and verifies `404` afterward + temp dir removed.
- `test_cross_session_access_and_wipe_forbidden`: Session A creates a batch; Session B (different `df_session` cookie) attempts `GET /api/engine/batches/{id}`, `GET /download`, and `DELETE /api/engine/batches/{id}` -> all assert `403`!
- `test_batch_zip_deduplicates_colliding_filenames`: uploads `report.docx` and `report.pdf` (converting both or merging/compressing into colliding `.pdf` names), calls `GET /api/engine/batches/{id}/download-zip`, opens ZIP and asserts `["report.pdf", "report (2).pdf"]` (exact collision-safe naming).
- `test_ttl_sweeper_cleans_expired_batch_directories`: creates an expired temp batch dir with `mtime` in the past (`> ttl_seconds`), runs `sweep_expired_batches()`, asserts directory deleted.
- `test_stateless_convert_and_encrypted_unlock_flow`: posts encrypted PDF to `POST /api/engine/stateless/convert` without password -> returns `422` JSON `{ code: "needs_password", encryption_kind: "pdf" }`; posts again with `password` -> streams valid converted `.docx` + `X-Docforge-Meta` header!

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_jobs_and_stateless_api.py -v`
Expected: FAIL with `404` / `ModuleNotFoundError`

- [ ] **Step 3: Implement `preview.py`, `job_manager.py`, `routers/jobs.py`, `routers/stateless.py`, and update `main.py`**

Key implementation details:
- `preview.py`: for `.pdf` outputs -> renders first up to 12 pages as `120 DPI` PNG thumbnails + supports lazy page rendering; for `.docx`/`.pptx` -> converts via COM/LibreOffice to temp preview PDF -> PNG thumbnails when available, otherwise extracts structured outline/slide cards (`kind="slides_summary"` or `"doc_summary"`) so every conversion has an informative preview.
- `job_manager.py`: per-batch `BatchRecord` tied to `session_id`; bounded `asyncio.Semaphore` for Python tasks while COM tasks flow through `com_worker`; `asyncio.Queue` subscribers for SSE; `make_unique_zip_name()` prevents duplicate ZIP entries.
- `stateless.py`: handles `convert` cleanly in one HTTP request—downloads `url` inputs via `httpx` (streaming) or reads direct upload `<=4.5 MB`, runs conversion in `tempfile.TemporaryDirectory`, and returns `StreamingResponse` (with base64 preview thumbnails or summary JSON inside `X-Docforge-Meta` header—kept compact `< 8 KB`—or JSON envelope with inline small preview URLs) so Vercel Function response streaming bypasses the `4.5 MB` body limit! Wait: keep `X-Docforge-Meta` header strictly metadata (`stats`, `warnings`, `output_filename`, `content_type`), and let `/api/engine/stateless/preview` return preview PNG thumbnails on demand from the saved Blob URL (or client-side `pdfjs`/image preview in `stateless_direct` mode)! That keeps headers tiny (`< 2 KB`) and never risks HTTP header size overflow!

- [ ] **Step 4: Run entire backend test suite**

Run: `uv run pytest -v`
Expected: ALL backend tests PASS

- [ ] **Step 5: Commit Task 7**

```bash
git add apps/api/app/services/preview.py apps/api/app/services/job_manager.py apps/api/app/routers/jobs.py apps/api/app/routers/stateless.py apps/api/app/main.py apps/api/tests/test_jobs_and_stateless_api.py
git commit -m "feat(api): add batch job manager, SSE events, preview renderer, ZIP export, and stateless Vercel endpoints"
```

---

### Task 8: Next.js Foundation, Design Tokens, API/Blob Orchestration & Cron Cleanup (`apps/web`)

**Files:**
- Create: `apps/web/package.json`, `apps/web/tsconfig.json`, `apps/web/next.config.ts`, `apps/web/postcss.config.mjs`
- Create: `apps/web/src/app/layout.tsx`, `apps/web/src/app/globals.css`
- Create: `apps/web/src/lib/types.ts`, `apps/web/src/lib/tools.ts`, `apps/web/src/lib/validators.ts`, `apps/web/src/lib/session.ts`, `apps/web/src/lib/api-client.ts`
- Create: `apps/web/src/app/api/engine/[...path]/route.ts`
- Create: `apps/web/src/app/api/blob/upload/route.ts`
- Create: `apps/web/src/app/api/web/jobs/route.ts`
- Create: `apps/web/src/app/api/web/jobs/[batchId]/route.ts`
- Create: `apps/web/src/app/api/cron/cleanup/route.ts`
- Test: `apps/web/src/__tests__/validators.test.ts`

**Interfaces:**
- Consumes: FastAPI `/api/engine/*` endpoints from Tasks 1, 2, 7
- Produces:
  - `ToolDefinition`, `TOOL_REGISTRY`, `getCompatibleTargets(ext)` in `src/lib/tools.ts`
  - `validatePageRanges(spec, totalPages)`, `validateUploadSize(fileSizeBytes, storageMode, maxFileMb)` in `src/lib/validators.ts`
  - `DocForgeClient` (`fetchCapabilities`, `inspectFiles`, `submitBatch`, `unlockJob`, `getPreview`, `downloadUrl`, `downloadZipUrl`, `wipeBatch`) transparently handling `local` vs `vercel_blob` vs `stateless_direct` in `src/lib/api-client.ts`

- [ ] **Step 1: Scaffold Next.js 16 TypeScript + Tailwind v4 app (`apps/web`)**

Create `apps/web/package.json` (`next`, `react`, `react-dom`, `lucide-react`, `@vercel/blob`, `jszip`, `tsx` / `vitest`, `typescript`, `tailwindcss`, `@tailwindcss/postcss`), `next.config.ts` with `output: 'standalone'`, and run `npm install`.

- [ ] **Step 2: Write failing unit tests for validators, tool compatibility matrix, and 4 MB `stateless_direct` guard**

```ts
// apps/web/src/__tests__/validators.test.ts
import { describe, it, expect } from 'vitest';
import { validatePageRanges, validateUploadSize } from '../lib/validators';
import { getCompatibleTargets } from '../lib/tools';

describe('validators & tool mapping', () => {
  it('validates split/extract page ranges', () => {
    expect(validatePageRanges('1-3, 5', 6)).toEqual({ valid: true, pages: [1, 2, 3, 5] });
    expect(validatePageRanges('5-2', 6).valid).toBe(false);
    expect(validatePageRanges('0-2', 6).valid).toBe(false);
    expect(validatePageRanges('1-99', 6).valid).toBe(false);
  });

  it('blocks >4MB uploads upfront when storage_mode is stateless_direct', () => {
    const tooBig = 5 * 1024 * 1024;
    const res = validateUploadSize(tooBig, 'stateless_direct', 100);
    expect(res.allowed).toBe(false);
    expect(res.reason).toContain('4 MB');
    expect(validateUploadSize(tooBig, 'local', 100).allowed).toBe(true);
    expect(validateUploadSize(tooBig, 'vercel_blob', 100).allowed).toBe(true);
  });

  it('maps compatible targets per extension', () => {
    expect(getCompatibleTargets('docx').map((t) => t.id)).toEqual(['docx_to_pdf', 'docx_to_pptx']);
    expect(getCompatibleTargets('pdf').map((t) => t.id)).toContain('pdf_to_docx');
  });
});
```

- [ ] **Step 3: Run frontend tests to verify failure**

Run: `npx vitest run` (in `apps/web`)
Expected: FAIL with module not found

- [ ] **Step 4: Implement Next.js layout, Precision Paper & Ink CSS tokens, lib modules, proxy, Blob orchestrator, and Cron cleanup**

Key implementation notes:
- `layout.tsx`: loads `Lexend` and `Source_Sans_3` via `next/font/google`, sets theme initialization script (avoiding flash of wrong theme), metadata `"DocForge Office — Document Conversion Workbench"`.
- `globals.css`: defines light & dark CSS custom properties (`--bg-canvas: #F6F7F9`, `--bg-surface: #FFFFFF`, `--ink-primary: #0F172A`, `--accent-primary: #1D4ED8`, etc.) and `prefers-reduced-motion` rules.
- `/api/engine/[...path]/route.ts`: streams `GET`/`POST`/`DELETE` to `process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000"`, forwarding cookies (`df_session`) and `Set-Cookie` headers cleanly without buffering SSE or downloads!
- `/api/blob/upload/route.ts`: uses `handleUpload` from `@vercel/blob/client`, ensures anonymous `df_session` cookie exists, scopes blob path prefix to `docforge/<sessionHash>/...`, enforces max 100 MB & allowed content types.
- `/api/web/jobs/route.ts` & `[batchId]/route.ts`: when `BLOB_READ_WRITE_TOKEN` is set, orchestrates `BACKEND_INTERNAL_URL/api/engine/stateless/convert` calls, persists converted output & metadata JSON to Private Vercel Blob (`access: 'private'`), streams private blob downloads & server-built ZIPs verified against `df_session`, supports immediate `DELETE` wipe, and uses Next.js `after()` to purge expired blobs (`> 20 min`) opportunistically alongside `/api/cron/cleanup`.
- `api-client.ts`: inspects `/api/engine/capabilities` once on mount and automatically picks the optimal transport (`local`, `vercel_blob`, or `stateless_direct` with client-side `jszip` batching).

- [ ] **Step 5: Run frontend tests & typecheck**

Run: `npx vitest run && npx tsc --noEmit`
Expected: PASS with 0 errors

- [ ] **Step 6: Commit Task 8**

```bash
git add apps/web
git commit -m "feat(web): initialize Next.js 16 foundation, Precision Paper & Ink tokens, and Vercel Blob/proxy layer"
```

---

### Task 9: Precision Paper & Ink Office Workbench UI & Preview Drawer (`apps/web`)

**Files:**
- Create: `apps/web/src/components/TopBar.tsx`
- Create: `apps/web/src/components/ToolboxRail.tsx`
- Create: `apps/web/src/components/DropzoneStage.tsx`
- Create: `apps/web/src/components/QueueItemCard.tsx`
- Create: `apps/web/src/components/ItemOptionsDrawer.tsx`
- Create: `apps/web/src/components/PreviewDrawer.tsx`
- Create: `apps/web/src/components/Workbench.tsx`
- Create: `apps/web/src/app/page.tsx`
- Create: `apps/web/src/app/loading.tsx`
- Test: `apps/web/src/__tests__/tools.test.tsx`

**Interfaces:**
- Consumes: `DocForgeClient`, `TOOL_REGISTRY`, `validatePageRanges`, `validateUploadSize`, `types.ts` from Task 8
- Produces: Complete responsive office workbench page at `/`

- [ ] **Step 1: Write failing component/behavior tests (`tools.test.tsx`)**

Verify tool switching (`Smart Convert`, `Merge PDF`, `Split PDF`, `DOCX → PPTX`), accessible `Move Up`/`Move Down` ordering helper functions, and `needs_password` + `scanned_pdf` UI state transitions (using Vitest + `@testing-library/react` or pure state reducer tests).

- [ ] **Step 2: Run tests to verify failure**

Run: `npx vitest run`
Expected: FAIL

- [ ] **Step 3: Implement all Precision Paper & Ink UI components**

Design & UX enforcement checklist:
- **No AI clichés:** No generic emoji icons (`lucide-react` SVGs only), no `→` text arrows tacked onto button labels (`Convert all`, `Download .pptx`, `Download all (.zip)`), no all-caps tracked-out decorative eyebrow badges above every heading, no identical grey-shadow card soup.
- **Top Utility Bar (`TopBar.tsx`, 56px):** Crisp `DocForge Office` mark, live Engine Status badge (`Microsoft Office + Python` or `LibreOffice + Tesseract`), TTL Auto-wipe pill + `Wipe temporary files` button, Light/Dark mode toggle (`>=44px` tap target).
- **Left Toolbox Rail (`ToolboxRail.tsx`, 240px desktop / horizontal drawer on mobile `<1024px`):** Categories (`Smart Convert`, `Documents`, `Office & Images`, `PDF Utilities`) with clean active indicator and tool count/accept hint.
- **Main Stage (`Workbench.tsx` + `DropzoneStage.tsx`):** Single generous dropzone supporting drag-and-drop, keyboard activation (`Enter`/`Space`), clipboard paste (`Ctrl+V` for images), and multi-file selection. Shows storage/size limit context clearly.
- **Batch Queue (`QueueItemCard.tsx` + `ItemOptionsDrawer.tsx`):**
  - Displays crisp file badge (`DOCX`, `PDF`, `XLSX`, `PPTX`, `IMG`), size (`tabular-nums`), detected metadata (`14 pages`, `Scanned PDF`, `Encrypted`), target dropdown (in Smart Convert), and inline expandable options (`Smart Editable` vs `Exact Visual`, slide theme, 16:9/4:3, OCR toggle + `English` / `Bangla + English` selector, Excel fit-to-width & orientation, split ranges, compression preset).
  - Scanned PDFs automatically surface an accessible amber status hint linking to the OCR toggle.
  - Locked PDFs/OOXML files reveal an inline password input with `aria-describedby` error message and `Unlock & convert` action.
  - Multi-file `Merge PDF` and `Images → PDF` stages include drag-to-reorder AND explicit keyboard-focusable `Move Up` / `Move Down` buttons.
- **Sticky Batch Bar + `PreviewDrawer.tsx`:**
  - `Convert all`, `Download all (.zip)`, and `Clear queue`.
  - Clicking `Preview` opens the slide-over / split preview panel showing zoomable PDF viewer or page PNG thumbnails or structured slide outline cards, compression savings (`Before → After, -58%`), conversion warnings, and 1-click `Download` button.

- [ ] **Step 4: Run tests, typecheck, and production Next.js build**

Run: `npx vitest run && npx tsc --noEmit && npm run build`
Expected: PASS with clean production build (including `.next/standalone`)

- [ ] **Step 5: Commit Task 9**

```bash
git add apps/web
git commit -m "feat(web): build Precision Paper & Ink office workbench UI, preview drawer, and accessible controls"
```

---

### Task 10: Vercel Services Config, Container Parity, Electron Desktop App & GitHub Actions

**Files:**
- Create: `apps/api/Dockerfile.vercel`
- Create: `apps/api/docforge_entry.py`
- Create: `vercel.json`
- Create: `docker-compose.yml`
- Create: `scripts/dev.ps1`
- Create: `apps/desktop/package.json`
- Create: `apps/desktop/tsconfig.json`
- Create: `apps/desktop/src/main.ts`
- Create: `apps/desktop/src/preload.ts`
- Create: `apps/desktop/electron-builder.yml`
- Create: `.github/workflows/desktop-release.yml`
- Create: `README.md`
- Test: `apps/api/tests/test_entry_smoke.py`

**Interfaces:**
- Consumes: `apps/api/app/main.py` (`app`), `apps/web` standalone build (`.next/standalone`)
- Produces: Complete local dev runner, Vercel Services deployment config (`vercel.json` + `Dockerfile.vercel`), Electron desktop shell, and GitHub Actions desktop installer workflow.

- [ ] **Step 1: Write `test_entry_smoke.py` verifying `docforge_entry` port binding & startup config**

Test importing `docforge_entry` helper `build_uvicorn_config(port)` and verifying `127.0.0.1` binding + `DOCFORGE_RUNTIME=desktop`.

- [ ] **Step 2: Create `Dockerfile.vercel`, `vercel.json`, `docker-compose.yml`, and `scripts/dev.ps1`**

- `apps/api/Dockerfile.vercel`: Python 3.14 slim base + `uv` + `libreoffice-writer`, `libreoffice-calc`, `libreoffice-impress`, `tesseract-ocr`, `tesseract-ocr-eng`, `tesseract-ocr-ben`, `fonts-noto-core`, `fonts-lohit-beng`, `libgl1`, `libglib2.0-0`; copies `pyproject.toml`, `uv.lock`, runs `uv sync --frozen --no-dev`; serves `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-80}` (honors Vercel container `PORT` / port `80` rule).
- `vercel.json`: Configures **Vercel Services** (`frontend` at `apps/web` with `BACKEND_INTERNAL_URL` binding; `backend` at `apps/api` with `runtime: "container"`, `entrypoint: "Dockerfile.vercel"`, `maxDuration: 300`), public rewrites (`/api/engine/(.*)` → `backend`, `/(.*)` → `frontend`), and Hobby-compatible daily cron (`/api/cron/cleanup` at `"0 0 * * *"`).
- `scripts/dev.ps1`: Starts `uv run uvicorn app.main:app --port 8000` and `npm run dev` concurrently for instant Windows local testing.

- [ ] **Step 3: Implement `apps/desktop` Electron shell & `.github/workflows/desktop-release.yml`**

- `apps/desktop/src/main.ts`:
  - Resolves free ephemeral localhost ports (`findFreePort()`).
  - Spawns `docforge-api.exe` (packaged) or `uv run` (dev) on `127.0.0.1:<apiPort>` with `DOCFORGE_RUNTIME=desktop`.
  - Spawns Next.js standalone `server.js` on `127.0.0.1:<webPort>` with `BACKEND_INTERNAL_URL=http://127.0.0.1:<apiPort>`.
  - Polls `http://127.0.0.1:<apiPort>/api/engine/health` and `http://127.0.0.1:<webPort>` until ready, opens `BrowserWindow`, handles downloads cleanly in Electron session, and kills both child processes cleanly on `will-quit` / `window-all-closed`.
- `.github/workflows/desktop-release.yml`:
  - Runs on `push` tags `v*` and `workflow_dispatch`.
  - Matrix: `windows-latest` (`NSIS .exe` + portable `.exe`) and `ubuntu-latest` (`.AppImage`).
  - Installs `uv`, runs `uv sync --locked` + `uv run pyinstaller` (`onedir` bundling `docforge_entry.py` + `rapidocr_onnxruntime` resources), builds `apps/web` (`npm ci && npm run build`), copies Next.js standalone + static + public assets into `apps/desktop/resources/web`, runs `electron-builder`, uploads artifacts, and attaches installers to GitHub Releases on tags.

- [ ] **Step 4: Run full verification suite (Backend + Frontend + Desktop TypeScript + E2E Browser Smoke)**

- `apps/api`: `uv run pytest -v`
- `apps/web`: `npx vitest run && npx tsc --noEmit && npm run build`
- `apps/desktop`: `npm install && npm run build` (compiles `main.ts` / `preload.ts`)
- Start local FastAPI + Next.js via `scripts/dev.ps1` (or background jobs) and run live browser E2E verification across `DOCX → PDF`, `DOCX → PPTX`, `PDF → DOCX`, `Merge`, `Compress`, preview drawer, dark mode toggle, and `1440px` + `375px` responsive checks!

- [ ] **Step 5: Commit Task 10**

```bash
git add apps/api/Dockerfile.vercel apps/api/docforge_entry.py vercel.json docker-compose.yml scripts/dev.ps1 apps/desktop .github README.md apps/api/tests/test_entry_smoke.py
git commit -m "feat: add Vercel Services container config, Electron desktop shell, and GitHub Actions installer workflow"
```

---

## Self-Review Results
- **Spec Coverage:** Every requirement in the spec (Hybrid Windows COM + Linux LibreOffice/Docker, all 9 conversion/PDF tools, smart editable + exact visual `DOCX/PDF → PPTX`, Hybrid OCR `eng` + `ben+eng`, OOXML + PDF inline password unlock, Private Vercel Blob + `<=4 MB` fallback, session-scoped isolation & wipe, Precision Paper & Ink UI, Electron + GitHub Actions installer, Vercel Services config) maps 1:1 to Tasks 1–10.
- **Type & Endpoint Consistency:** All routes use `/api/engine/*` for FastAPI, `/api/blob/*` + `/api/web/*` + `/api/cron/cleanup` for Next.js; `CapabilitiesResponse`, `InspectFileResult`, `ConversionOptions`, `NeedsPasswordError`, and `df_session` stay consistent across Tasks 1–10.
- **Review Focus Coverage:** All 5 failure modes are explicitly pinned with tests in Tasks 2, 3, 4, 5, 6, 7, and 8.

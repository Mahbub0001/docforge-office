# DocForge Office — Design Specification

**Date:** 2026-12-02  
**Workspace:** `e:\Projects\web projects\desktop-tool`  
**Status:** Updated After Builder Check — Ready for Approval

---

## 1. Intent & Why

Build **DocForge Office**, an internal office document conversion and PDF utility toolbox that runs seamlessly in **two deployment modes from one unified codebase**:
1. **Web Application on Vercel** (Next.js frontend + containerized FastAPI backend via Vercel Services, with LibreOffice + Tesseract `ben+eng` + Noto/Bangla fonts).
2. **Installable Desktop Application built via GitHub Actions** (Electron packaging Next.js standalone + bundled Python FastAPI sidecar, leveraging local Microsoft Office COM automation on Windows when available and running 100% offline with zero upload limits).

Public online converters expose sensitive office documents to external third parties, enforce restrictive caps, choke on encrypted or scanned PDFs, and mangled layouts on Word-to-PowerPoint or Excel-to-PDF conversions. DocForge Office gives staff a single, authoritative, zero-login workbench both on the web and as an installed desktop app.

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- **High-Fidelity Office Conversions:** Support `DOCX/DOC ↔ PDF`, `PPTX/PPT → PDF`, `XLSX/XLS → PDF`, `DOCX → PPTX`, `PDF → PPTX`, `Images ↔ PDF`, plus `Merge PDF`, `Split PDF`, and `Compress PDF`.
- **Dual Deployment Parity (Web + Desktop):**
  - **Vercel Web:** Deploy Next.js + containerized FastAPI (`uv`) together via **Vercel Services** (note: currently in Beta on all plans), handling files > 4.5 MB and cross-instance state cleanly via Private Vercel Blob (with a zero-config stateless `<= 4 MB` fallback when Blob is not attached).
  - **Desktop App (GitHub Actions):** Automated CI workflow builds an installable Windows `.exe` (NSIS installer + portable) and Linux `.AppImage` combining the exact same Next.js UI and FastAPI engine locally with zero cloud dependency.
- **Intelligent `DOCX → PPTX` & `PDF → PPTX`:** Default to clean, editable, overflow-safe slides built from document hierarchy (headings, bullets, native tables, images, plus OCR bounding boxes when enabled on scanned PDFs) with an optional **Exact Visual Layout (Page-Image Slides)** toggle.
- **Resilient Office Edge Cases:** Pre-flight inspection for scanned (image-only) PDFs, Hybrid OCR (`RapidOCR` built-in for zero-setup English scans + automatic `Tesseract ben+eng` for Bangla scans in Docker/when installed), inline password unlock for both encrypted PDFs and modern OOXML files (`.docx`/`.xlsx`/`.pptx` via `msoffcrypto-tool`), Excel auto-fit printing to PDF, EXIF-aware image handling, and UTF-8 / Bangla Unicode preservation.
- **Effortless Office Workflow:** Unified Precision Paper & Ink workbench with smart format detection, categorized toolbox rail, batch queue, in-browser output preview, single-file and `.zip` download, and ephemeral auto-wipe privacy cleanup.

### Non-Goals
- User accounts, login walls, or multi-tenant billing (internal zero-login office tool, isolated anonymously per browser session via `HttpOnly` cookie on shared web deployments).
- Permanent cloud document library or collaborative live document editing.
- Signed macOS `.dmg` distribution in CI without Apple Developer signing certificates (focuses on Windows `.exe` primary + Linux `.AppImage` secondary).

### Anti-Goals
- Sending documents to third-party conversion SaaS APIs.
- Running concurrent Windows MS Office COM calls on parallel threads (causes Word/PowerPoint/Excel RPC crashes and hung background processes).
- Allowing `DOCX → PPTX` text to silently overflow off slide bounds.
- Exceeding Vercel's 4.5 MB function request-body limit on uploads or losing state across stateless Vercel container instances.
- Silently misclassifying OLE2-encrypted `.docx`/`.xlsx`/`.pptx` files as corrupted ZIPs or hanging Office COM on password prompts.

---

## 3. Environment & Technical Constraints

- **Frontend Stack:** Next.js 16 (App Router, TypeScript, Tailwind CSS, `output: 'standalone'`) in `apps/web`.
- **Backend Stack:** Python 3.14 + FastAPI managed strictly via `uv` (`pyproject.toml` + `uv.lock`) in `apps/api`.
- **Desktop Packaging:** Electron + `electron-builder` in `apps/desktop`, spawning Next.js standalone server + `PyInstaller` (`onedir`) FastAPI binary (`docforge-api`).
- **Verified Windows Host Capabilities:**
  - Node.js `v24.18.0`, npm
  - Python `3.14.6`, `uv 0.12.17`
  - Microsoft Office 16 (`WINWORD.EXE`, `POWERPNT.EXE`, `EXCEL.EXE`)
  - Pandoc (`D:\anaconda\Library\bin\pandoc.exe`)
  - `soffice` (LibreOffice) & `tesseract` not installed on local Windows host (auto-detected if added later; bundled inside `apps/api/Dockerfile.vercel` for Linux/Vercel).
- **Verified Python 3.14 Wheel Availability:** `fastapi`, `uvicorn`, `pymupdf`, `pdf2docx`, `python-docx`, `python-pptx`, `pywin32`, `pypdf`, `pikepdf`, `pillow`, `img2pdf`, `rapidocr-onnxruntime`, `onnxruntime`, `openpyxl`, `msoffcrypto-tool`, `pytesseract`, `httpx`.
- **Vercel Platform Constraints & Solutions:**
  - *Request Body Limit:* Vercel Functions cap direct HTTP request bodies at **4.5 MB** (`413`). Uploads `> 4 MB` on Vercel use `@vercel/blob/client` direct browser-to-Private-Blob upload; outputs stream directly (exempt from response body cap) or persist to Private Vercel Blob.
  - *Bundle / Container Size:* `Dockerfile.vercel` bundles LibreOffice + Tesseract (`ben+eng`) + Noto Bangla fonts + Python wheels, requiring Fluid Compute **Large Functions** (`VERCEL_SUPPORT_LARGE_FUNCTIONS=1`, up to 5 GB).
  - *Statelessness:* On Vercel Web, batch metadata, preview images, and converted outputs live in Private Vercel Blob (with `/api/cron/cleanup` TTL purging) rather than container `/tmp` across requests.
  - *Execution Duration:* `maxDuration: 300` (5 min default on Hobby/Pro Fluid Compute).
- **Configurable Limits (Environment Variables):**
  - `DOCFORGE_MAX_FILE_MB=100`
  - `DOCFORGE_MAX_BATCH_MB=300`
  - `DOCFORGE_JOB_TTL_SECONDS=1200` (20-minute auto-wipe)
  - `DOCFORGE_COM_TIMEOUT_SECONDS=120`
  - `DOCFORGE_STORAGE_MODE=auto` (`local` | `vercel_blob` | `stateless_direct`)

---

## 4. Architectural Approaches Considered

| Approach | Summary | Trade-offs | Decision |
|---|---|---|---|
| **A. Modular Monorepo + Hybrid Runtime & Storage Adapter (Vercel Services + Electron Sidecar)** | `apps/web` (Next.js) + `apps/api` (FastAPI/`uv`) + `apps/desktop` (Electron). Runtime switches cleanly between Local/Desktop (in-process bounded queue, local temp TTL, MS Office COM) and Vercel Web (Vercel Services container `Dockerfile.vercel` + Private Vercel Blob / stateless `<=4 MB` fallback). | Single codebase powers both Vercel web and offline Windows desktop installer; zero 4.5 MB breakage on web; zero MS Office COM collisions on desktop. | **Selected** |
| **B. Stateless Synchronous Streaming API Only** | Direct POST-to-response byte streaming with no Blob or job queue. | Breaks on Vercel uploads `> 4.5 MB`, crashes Windows MS Office COM under concurrent batch uploads, and fails inline password retry. | Rejected |
| **C. Distributed Celery + Redis + MinIO Stack** | External Redis broker + Celery workers + S3 storage. | Over-engineered for desktop packaging (cannot bundle Redis cleanly into a zero-setup Windows `.exe`) and unnecessary on Vercel Services. | Rejected |

---

## 5. System Architecture

### 5.1 Repository Layout
```text
desktop-tool/
├── apps/
│   ├── web/                          # Next.js App Router frontend (standalone build)
│   │   └── src/app/api/
│   │       ├── blob/upload/route.ts  # @vercel/blob/client upload token handler
│   │       ├── web/jobs/...          # Vercel Blob batch orchestrator & download proxy
│   │       ├── cron/cleanup/route.ts # Scheduled Private Blob TTL sweeper
│   │       └── engine/[...path]/     # Local/Desktop proxy to FastAPI BACKEND_INTERNAL_URL
│   ├── api/                          # FastAPI + uv backend
│   │   ├── pyproject.toml
│   │   ├── uv.lock
│   │   ├── Dockerfile.vercel         # LibreOffice + Tesseract (ben+eng) + Noto Bangla fonts
│   │   ├── docforge_entry.py         # PyInstaller entrypoint for Desktop sidecar
│   │   ├── app/
│   │   │   ├── main.py
│   │   │   ├── config.py
│   │   │   ├── models/
│   │   │   ├── services/
│   │   │   │   ├── capabilities.py   # Probes COM / LibreOffice / RapidOCR / Tesseract / Storage
│   │   │   │   ├── inspector.py      # Magic bytes, OLE2 EncryptedPackage, PDF density & encryption
│   │   │   │   ├── session.py        # Signed/HMAC anonymous session scoping
│   │   │   │   ├── job_manager.py    # Local bounded async queue, SSE, TTL auto-wipe
│   │   │   │   ├── com_worker.py     # Dedicated single-thread STA executor for MS Office
│   │   │   │   ├── ocr_service.py    # Hybrid OCR: Tesseract (ben+eng) or RapidOCR (eng)
│   │   │   │   └── converters/
│   │   │   │       ├── office_to_pdf.py
│   │   │   │       ├── pdf_to_docx.py
│   │   │   │       ├── doc_to_pptx.py
│   │   │   │       ├── pdf_to_pptx.py
│   │   │   │       ├── images_pdf.py
│   │   │   │       └── pdf_ops.py    # Merge, Split, Compress
│   │   │   └── routers/
│   │   │       ├── health.py
│   │   │       ├── inspect.py
│   │   │       ├── jobs.py
│   │   │       └── stateless.py      # Single-request convert/inspect/preview for Vercel
│   │   └── tests/
│   └── desktop/                      # Electron shell + electron-builder config
│       ├── package.json
│       ├── src/main.ts               # Spawns docforge-api + Next.js standalone, manages window & downloads
│       ├── src/preload.ts
│       └── electron-builder.yml
├── .github/workflows/
│   └── desktop-release.yml           # Builds Python sidecar + Next.js + Electron Windows/Linux installers
├── vercel.json                       # Vercel Services (frontend + backend container) + rewrites + cron
├── docker-compose.yml                # Local Docker verification of full Vercel-parity container
├── scripts/
│   └── dev.ps1                       # Starts FastAPI (uv) + Next.js concurrently on Windows
└── docs/superpowers/specs/
```

### 5.2 Runtime Modes: Desktop vs. Vercel Web
1. **Desktop / Local Mode (`DOCFORGE_RUNTIME=desktop|local`):**
   - Electron (or `dev.ps1`) boots `docforge-api` on `127.0.0.1:<apiPort>` and Next.js on `127.0.0.1:<webPort>`.
   - `/api/engine/*` proxies directly to `http://127.0.0.1:<apiPort>`.
   - Uses in-process bounded job queue + SSE progress + local `tempfile` storage (`100 MB`+ files supported offline) + Windows MS Office COM STA worker when Office is present (falling back to LibreOffice if installed).
2. **Vercel Web Mode (`VERCEL=1`):**
   - `vercel.json` configures **Vercel Services** (Beta):
     - `frontend` (`apps/web`, Next.js) with `BACKEND_INTERNAL_URL` service binding to `backend`.
     - `backend` (`apps/api`, `runtime: "container"`, `entrypoint: "Dockerfile.vercel"`).
     - Public rewrites route `/api/engine/(.*)` → `backend`, `/api/(.*)` and `/(.*)` → `frontend`.
   - **Storage Path A (`BLOB_READ_WRITE_TOKEN` configured — Recommended Production):**
     - Browser uploads files directly to Private Vercel Blob via `@vercel/blob/client` (`/api/blob/upload`), bypassing the 4.5 MB request body cap cleanly.
     - Next.js orchestrates conversion via private `BACKEND_INTERNAL_URL` calls to FastAPI stateless endpoints (`/api/engine/stateless/*`), saves resulting output & preview PNGs in Private Vercel Blob scoped to an anonymous `HttpOnly` session cookie (`df_session`), and serves inline preview, download, `.zip` export, manual `Wipe`, and scheduled Vercel Cron cleanup (`/api/cron/cleanup`).
   - **Storage Path B (No Blob token configured — Zero-Config Fallback):**
     - Files `<= 4 MB` run via single-request stateless conversion (`/api/engine/stateless/convert`), returning converted file bytes + preview metadata directly to browser memory (Blob URLs for preview, single download, and client-side `jszip` batch ZIP). Files `> 4 MB` display an inline notice explaining that connecting Vercel Blob enables large web uploads (while Desktop handles up to 100 MB offline).

### 5.3 Hybrid Engine Routing & Concurrency Safety
- **Startup Capability Detection (`GET /api/engine/capabilities`):**
  - Reports active engines (`word_com`, `ppt_com`, `excel_com`, `libreoffice`), OCR engines (`rapidocr`, `tesseract_eng`, `tesseract_ben`), `storage_mode` (`local`, `vercel_blob`, `stateless_direct`), and `max_file_mb`.
- **Serialized MS Office COM Worker (`com_worker.py`):**
  - Dedicated single-threaded STA executor (`max_workers=1`) calling `pythoncom.CoInitialize()` / `CoUninitialize()` per task, `Visible=False`, `DisplayAlerts=False`, strict timeout watchdog (`DOCFORGE_COM_TIMEOUT_SECONDS`), and guaranteed COM release/cleanup.
- **Isolated LibreOffice Headless Runner:**
  - Invokes `soffice --headless --norestore -env:UserInstallation=file:///<job_isolated_profile> --convert-to pdf` so concurrent LibreOffice jobs never collide on user profile locks.

---

## 6. Conversion Matrix & Edge-Case Specifications

### 6.1 Pre-Flight File Inspection (`POST /api/engine/inspect`)
Runs immediately when files are staged (accepts either direct multipart upload `<= 4 MB` / local, or `blob_url`):
- **Container & Magic-Byte Validation:** Distinguishes valid ZIP-OOXML (`.docx`/`.pptx`/`.xlsx`), legacy OLE2 (`.doc`/`.ppt`/`.xls`), OLE2 `EncryptedPackage` (password-protected modern OOXML!), PDF header (`%PDF-`), and image signatures—preventing misrenamed or corrupted files from hitting Office COM.
- **Encrypted Office Detection:** Detects `EncryptedPackage` inside `.docx`/`.xlsx`/`.pptx` via `msoffcrypto-tool` and sets `is_encrypted=True, encryption_kind="ooxml"`. Legacy encrypted `.doc`/`.xls`/`.ppt` sets `unsupported_reason="Legacy encrypted binary Office files cannot be unlocked automatically—please remove the password or save as .docx/.xlsx/.pptx first."`.
- **PDF Analysis (`pymupdf` + `pikepdf`):**
  - Reports `page_count`, `is_encrypted`, and (when unencrypted) `pdf_type`: `native_text`, `hybrid`, or `scanned` (average `< 20` non-whitespace chars/page with page-sized image coverage).
  - Surfaces targeted hints (e.g., `"Scanned PDF detected — enable OCR for editable text"` + OCR language selector `English` / `Bangla + English` depending on detected OCR capability).

### 6.2 `DOCX / DOC → PDF`, `PPTX / PPT → PDF`, `XLSX / XLS → PDF`
- **Engine Priority:** Windows MS Office COM → LibreOffice headless (`soffice`).
- **Word (`DOCX/DOC → PDF`):** Final revision view cleanly exported (`include_comments: bool = False`), preserving complex tables, headers/footers, and Bangla/Unicode shaping.
- **PowerPoint (`PPTX/PPT → PDF`):** Options: `include_hidden_slides: bool = False`, `include_notes: bool = False`.
- **Excel (`XLSX/XLS → PDF`):** Options: `fit_to_page_width: bool = True` (`FitToPagesWide=1, FitToPagesTall=False`), `orientation: "auto" | "portrait" | "landscape"` (`auto` switches sheets with `> 6` populated columns to landscape so wide tables never split awkwardly).

### 6.3 Hybrid OCR & Encrypted Unlock (`PDF → DOCX`, `DOCX/XLSX/PPTX → *`)
- **Inline Password Unlock (`POST /api/engine/jobs/{job_id}/unlock` or stateless retry):**
  - Works seamlessly for **both** encrypted PDFs (`pikepdf` / `pymupdf`) and modern encrypted OOXML files (`.docx`/`.xlsx`/`.pptx` via `msoffcrypto-tool`).
  - Missing or invalid password puts the item into `needs_password` state with clear inline validation without requiring file re-upload.
- **Hybrid OCR Engine (`ocr_service.py`):**
  - Accepts `ocr_language: "eng" | "ben+eng"`.
  - When `ben+eng` is selected (or auto-selected when Tesseract `ben` traineddata is available, e.g., on Vercel container or local Windows with Tesseract installed): uses `pytesseract` (`ben+eng`, PSM 6/3, 250 DPI PyMuPDF render) with line/block bounding boxes.
  - When `eng` is selected or Tesseract is absent on Windows local: uses built-in pure-Python `rapidocr-onnxruntime` (`250 DPI` render) with zero external binary setup!
  - If user picks `ben+eng` on a Windows desktop where Tesseract isn't installed locally, UI clearly indicates `"Bangla OCR requires Tesseract locally (or use Web deployment)"` and gracefully falls back or blocks before wasting conversion time.
- **`PDF → DOCX`:**
  - Native/Hybrid PDFs convert via `pdf2docx.Converter` with optional 1-indexed `page_range` and post-processing XML control-character sanitization so Word never throws corrupted XML errors.
  - Scanned PDFs with `ocr_enabled=True` reconstruct reading-order paragraphs and line groups into editable `.docx`; with `ocr_enabled=False`, wrap pages cleanly with a visible warning notice.

### 6.4 `DOCX → PPTX` (Flagship Dual-Mode Converter)
- **Mode 1: `smart_editable` (Default):**
  - Iterates `doc.element.body` in strict document XML order (paragraphs, headings, lists, tables, inline drawings).
  - `Heading 1` creates Section/Title slides; `Heading 2` creates Content slides; `Heading 3` becomes bold subheaders.
  - **Overflow Auto-Pagination Guard:** Estimates wrapped lines + bullet budget per frame and automatically splits long sections across `"<Title> (cont.)"` continuation slides so text never overflows slide edges.
  - **Native Editable Tables:** Preserves tables as native PowerPoint tables with theme header fill + alternating shading, repeating headers automatically across split slides (`> 8` body rows).
  - **Embedded Images:** Places images into balanced 2-column text+image layouts or centered figure slides preserving aspect ratio.
  - **Options:** `aspect_ratio: "16:9" | "4:3"`, `theme: "corporate_slate" | "executive_navy" | "minimal_daylight"`, `max_bullets_per_slide: int = 6`.
- **Mode 2: `exact_visual` (Toggle):**
  - `DOCX → PDF` (MS Word COM or LibreOffice) → `200 DPI` PNG page renders via PyMuPDF → full-bleed centered PPTX slides.

### 6.5 `PDF → PPTX` (Dual-Mode + OCR Support)
- **Mode 1: `smart_editable` (Default):**
  - On native PDFs: extracts text blocks grouped by relative font size (heading vs body) via `pymupdf` (`page.get_text("dict")`) plus embedded images into positioned editable PowerPoint shapes.
  - On scanned PDFs with `ocr_enabled=True`: runs Hybrid OCR (`ocr_service.py`), clusters OCR bounding boxes into top-to-bottom heading/paragraph blocks, and generates editable PowerPoint text boxes sized proportionally to slide coordinates (plus clean background/figure crops if mixed).
  - On scanned PDFs with `ocr_enabled=False`: renders clean page-image slides with a visible notice.
- **Mode 2: `exact_visual` (Toggle):** Renders PDF pages at `200 DPI` PNG onto matching-aspect slides.

### 6.6 `Images ↔ PDF` & PDF Utilities (`Merge`, `Split`, `Compress`)
- **`Images → PDF`:** `PNG`, `JPG`, `WEBP`, `BMP`, `TIFF`; normalizes EXIF orientation; flattens alpha onto `#FFFFFF`; supports `page_size` (`fit` | `a4` | `letter`), `orientation` (`auto` | `portrait` | `landscape`), `margin_mm` (`0` | `10` | `20`), and drag + accessible button reordering; embeds via `img2pdf` / Pillow.
- **`PDF → Images`:** `PNG` or `JPG`, DPI `150` / `200` / `300`, optional `page_range`; single file output for 1 page, zero-padded `.zip` for multiple pages.
- **`Merge PDF`:** Combines 2+ PDFs in user-defined order with optional per-file ranges and inline encrypted PDF unlock, preserving outlines via `pikepdf`.
- **`Split PDF`:** `every_page` (ZIP), `ranges` (`"1-3, 5, 8-10"`), or `fixed_chunk` (`N` pages per file), with strict client + server range validation.
- **`Compress PDF`:** `high_quality` (200 DPI, q=85), `balanced` (144 DPI, q=72), `maximum` (96 DPI, q=55) via PyMuPDF image re-sampling + `pikepdf` stream optimization; reports `Before → After` & `% saved`; includes **anti-bloat guard** returning original bytes if compressed size >= original.

---

## 7. Frontend UI/UX Architecture (`/frontend-design` + `/ui-ux-pro-max`)

### 7.1 Design Tokens ("Precision Paper & Ink")
- **Light Mode (Default):**
  - `--bg-canvas`: `#F6F7F9` | `--bg-surface`: `#FFFFFF` | `--bg-subtle`: `#EEF1F5`
  - `--ink-primary`: `#0F172A` | `--ink-secondary`: `#475569` | `--border-hairline`: `#D8E0EA`
  - `--accent-primary`: `#1D4ED8` | `--accent-navy`: `#1E3A5F`
  - `--status-success`: `#15803D` | `--status-warn`: `#B45309` | `--status-error`: `#DC2626`
- **Dark Mode (Toggleable, persisted in `localStorage`):**
  - `--bg-canvas`: `#0D1117` | `--bg-surface`: `#161B22` | `--bg-subtle`: `#1E2530`
  - `--ink-primary`: `#F1F5F9` | `--ink-secondary`: `#94A3B8` | `--border-hairline`: `#2A323D` | `--accent-primary`: `#3B82F6`
- **Typography:** `Lexend` (`500–700`) for headings + `Source Sans 3` (`400–600`) with `tabular-nums` for metrics/sizes/page counts.
- **Icons:** `lucide-react` crisp SVGs (no emoji icons).

### 7.2 Layout & Key Interactions
```text
+------------------------------------------------------------------------------+
| DocForge Office    [Web / Desktop • Engines Active]   [Auto-wipe 19m] [Wipe] ◐|
+------------------+-----------------------------------------------------------+
| TOOLBOX          | WORKBENCH: Smart Convert (or active tool)                 |
| • Smart Convert  |  +-----------------------------------------------------+  |
|                  |  |  Drop DOCX, PPTX, XLSX, PDF, or Images here         |  |
| DOCUMENTS        |  |  [ Browse Files ]  •  Up to 100 MB per file         |  |
| • Word → PDF     |  +-----------------------------------------------------+  |
| • Word → PPTX    |                                                           |
| • PDF → Word     |  QUEUE (2 files)                         [Clear Queue]    |
| • PDF → PPTX     |  +-----------------------------------------------------+  |
|                  |  | DOCX  Q4_Report.docx (2.4 MB)  ->  [PPTX v]         |  |
| OFFICE & IMAGES  |  |   Theme: Corporate Slate  |  Mode: Smart Editable   |  |
| • PPTX → PDF     |  |   [Ready 100%]   [Preview]  [Download .pptx]   [x]  |  |
| • Excel → PDF    |  +-----------------------------------------------------+  |
| • Images → PDF   |  | PDF   Scan_Memo.pdf (4.1 MB) ⚠ Scanned PDF          |  |
| • PDF → Images   |  |   [x] Enable OCR  •  Language: [Bangla + English v] |  |
|                  |  |   [Converting 62% — Page 4/6...]               [x]  |  |
| PDF UTILITIES    |  +-----------------------------------------------------+  |
| • Merge PDF      |  | 1 of 2 ready           [Convert Pending] [Download ZIP]|
| • Split PDF      |  +-----------------------------------------------------+  |
+------------------+-----------------------------------------------------------+
```
- **Session-Scoped Privacy:** Anonymous `HttpOnly` session cookie (`df_session`) isolates batch history, previews, downloads, and `Wipe` requests per browser session on shared web deployments.
- **WCAG 2.2 Accessibility:** Minimum `44×44px` tap targets, visible `2px` focus rings, `Move Up`/`Move Down` buttons alongside drag handles for `Merge PDF` / `Images → PDF`, inline `aria-describedby` password & range error feedback, `prefers-reduced-motion` support, and responsive layouts from `1440px` down to `375px`.

---

## 8. GitHub Actions Desktop Packaging (`.github/workflows/desktop-release.yml`)

- **Triggers:** Tag push (`v*`) or manual `workflow_dispatch`.
- **Matrix Targets:**
  - `windows-latest`: Outputs `DocForge-Office-Setup-<version>.exe` (NSIS installer) and portable `.exe`.
  - `ubuntu-latest`: Outputs `DocForge-Office-<version>.AppImage` (optional Linux desktop build).
- **Build Pipeline:**
  1. `uv sync --locked` in `apps/api` + install `pyinstaller`, package `docforge_entry.py` into `onedir` bundle including `rapidocr_onnxruntime` assets.
  2. `npm ci && npm run build` in `apps/web` (`output: 'standalone'`), copy `.next/standalone`, `.next/static`, and `public` into `apps/desktop/resources/web`.
  3. Package `apps/desktop` via `electron-builder` and attach installers to workflow artifacts + GitHub Release.
- **Runtime Lifecycle (`apps/desktop/src/main.ts`):** Finds two ephemeral ports on `127.0.0.1`, launches `docforge-api` (`DOCFORGE_RUNTIME=desktop`), launches Next.js standalone server (`BACKEND_INTERNAL_URL=http://127.0.0.1:<apiPort>`), awaits `/api/engine/health`, opens `BrowserWindow`, handles file downloads cleanly via Electron download session, and kills both child processes cleanly on app quit.

---

## 9. Verification & Testing Plan

- **Backend (`apps/api` via `uv run pytest`):**
  - Unit tests: magic-byte & OLE2 `EncryptedPackage` detection, page-range parsing, `DOCX → PPTX` overflow pagination math, XML control-char sanitizer, anti-bloat compression guard, session HMAC verification, and TTL sweeper.
  - Round-trip integration tests with real generated `.docx` (headings, bullets, multi-page table, embedded PNG, Bangla UTF-8 text), `.pptx`, `.xlsx`, `.pdf`, encrypted PDF, encrypted `.docx`, and scanned-image PDF fixtures across local & stateless endpoints.
- **Container & Vercel Parity:**
  - Verify `apps/api/Dockerfile.vercel` builds cleanly and passes `pytest` inside Linux container with LibreOffice + Tesseract (`ben+eng`) + Noto Bangla fonts.
- **Frontend (`apps/web`) & Desktop (`apps/desktop`):**
  - TypeScript typecheck (`tsc --noEmit`), Next.js production build (`npm run build`), unit tests for range/option validators & API routing client.
  - Live end-to-end browser verification running FastAPI + Next.js concurrently (testing `DOCX → PDF`, `DOCX → PPTX`, `PDF → DOCX`, `Merge`, `Compress`, preview drawer, dark mode toggle, `1440px` & `375px` layouts) plus desktop Electron smoke verification.

# DocForge Office

**DocForge Office** is an internal office document conversion and PDF utility workbench built with a single unified codebase that runs in two modes:

1. **Web Application on Vercel** — Next.js 16 App Router frontend (`apps/web`) paired with a containerized Python 3.14 FastAPI conversion engine (`apps/api/Dockerfile.vercel`) via **Vercel Services**, bundling LibreOffice, Tesseract (`ben+eng`), RapidOCR, and Noto Bangla fonts.
2. **Installable Offline Desktop Application** — Electron shell (`apps/desktop`) packaging the Next.js standalone server and a PyInstaller `docforge-api` sidecar, leveraging local Windows Microsoft Office COM automation (`WINWORD.EXE`, `POWERPNT.EXE`, `EXCEL.EXE`) when installed and running 100% offline with up to 100 MB per file.

---

## Capabilities

- **Document & Office Conversions:** `DOCX/DOC → PDF`, `PPTX/PPT → PDF`, `XLSX/XLS → PDF` (with auto-fit landscape for wide sheets), `PDF → DOCX`, `DOCX → PPTX`, `PDF → PPTX`, `Images ↔ PDF`.
- **Smart Editable `DOCX → PPTX` & `PDF → PPTX`:** Overflow-safe slide pagination (`(cont.)`), repeating-header native PowerPoint tables, balanced 2-column image layouts, three Precision Paper & Ink themes, and an **Exact Visual** page-render toggle.
- **Hybrid OCR & Password Unlock:** Built-in English `RapidOCR` + `Tesseract (ben+eng)` support for scanned PDFs, plus inline password unlock for both encrypted PDFs and modern OOXML files (`.docx`, `.xlsx`, `.pptx`).
- **PDF Utilities:** `Merge PDF`, `Split PDF` (every page, custom ranges, or fixed chunks), and `Compress PDF` with an anti-bloat guard.
- **Session-Scoped Ephemeral Privacy:** Anonymous `HttpOnly` signed session cookie (`df_session`), 20-minute TTL auto-cleanup, and one-click temporary file wipe.

---

## Repository Layout

```text
desktop-tool/
├── apps/
│   ├── api/                 # Python 3.14 + FastAPI conversion engine (managed via uv)
│   ├── web/                 # Next.js 16 App Router workbench (output: 'standalone')
│   └── desktop/             # Electron shell & electron-builder config
├── .github/workflows/
│   └── desktop-release.yml  # Windows (.exe) & Linux (.AppImage) installer CI pipeline
├── scripts/
│   └── dev.ps1              # Concurrent local dev launcher for Windows
├── docker-compose.yml       # Local Docker verification matching Dockerfile.vercel
└── vercel.json              # Vercel Services + rewrites + daily Blob cleanup cron
```

---

## Local Development

### Prerequisites

- **Node.js 24 LTS** and `npm`
- **Python 3.14** and **`uv`** (`https://docs.astral.sh/uv/`)
- Optional on Windows: Microsoft Office (`Word`, `PowerPoint`, `Excel`) for local COM rendering, or LibreOffice (`soffice`) / Tesseract (`eng`, `ben`).

### Install Dependencies

```powershell
# Backend (apps/api)
cd apps/api
uv sync

# Frontend (apps/web)
cd ../web
npm install

# Desktop shell (optional, for Electron dev/packaging)
cd ../desktop
npm install
```

### Run Web + API Concurrently (Windows PowerShell)

From the repository root:

```powershell
.\scripts\dev.ps1
```

This starts:
- FastAPI backend on `http://127.0.0.1:8000` (`DOCFORGE_RUNTIME=local`)
- Next.js frontend on `http://127.0.0.1:3000` (`BACKEND_INTERNAL_URL=http://127.0.0.1:8000`)

Press `Ctrl+C` to terminate both process trees cleanly.

### Run Desktop Shell Locally

Build the standalone Next.js bundle first (or let `main.ts` fall back to `next dev`), then start Electron:

```powershell
cd apps/web
npm run build

cd ../desktop
npm run dev
```

Electron allocates two ephemeral `127.0.0.1` ports, starts the FastAPI sidecar (`DOCFORGE_RUNTIME=desktop`) and Next.js standalone server, waits for `/api/engine/health`, and terminates both child processes cleanly on exit.

### Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `DOCFORGE_RUNTIME` | `local` | Runtime hint (`local`, `desktop`) |
| `DOCFORGE_STORAGE_MODE` | `auto` | `local`, `vercel_blob`, or `stateless_direct` |
| `DOCFORGE_MAX_FILE_MB` | `100` | Maximum file size in MB (desktop/local/Vercel Blob) |
| `DOCFORGE_MAX_BATCH_MB` | `300` | Maximum batch total in MB |
| `DOCFORGE_JOB_TTL_SECONDS` | `1200` | Ephemeral job & Blob retention window (20 min) |
| `DOCFORGE_COM_TIMEOUT_SECONDS` | `120` | Windows Office COM watchdog timeout |
| `DOCFORGE_SESSION_SECRET` | ephemeral | HMAC key for signing `df_session` cookies (set stably on Vercel) |
| `BACKEND_INTERNAL_URL` | `http://127.0.0.1:8000` | FastAPI target for Next.js `/api/engine/*` proxy & orchestrator |
| `BLOB_READ_WRITE_TOKEN` | unset | Private Vercel Blob store token (enables >4 MB uploads on Vercel) |
| `CRON_SECRET` | unset | Optional bearer secret for `/api/cron/cleanup` |

---

## Local Container Parity (`docker-compose.yml`)

Verify the Linux container build (with LibreOffice, Tesseract `eng`/`ben`, and Noto Bangla fonts) alongside the Next.js standalone build:

```bash
docker compose up --build
```

- Web UI: `http://127.0.0.1:3000`
- FastAPI Engine: `http://127.0.0.1:8000/api/engine/health`

---

## Vercel Deployment (Vercel Services + Private Vercel Blob)

`vercel.json` uses **Vercel Services** to deploy both applications in one project:

- **`frontend`** (`apps/web`, Next.js): bound to `backend` via `BACKEND_INTERNAL_URL` service binding, with `maxDuration: 300` configured for API routes (`src/app/api/**/*.ts`).
- **`backend`** (`apps/api`, `runtime: "container"`, `entrypoint: "Dockerfile.vercel"`): containerized FastAPI engine with LibreOffice, Tesseract (`ben+eng`), and Bangla fonts listening on `${PORT:-80}`.
- **Rewrites:** `/api/engine/(.*)` routes directly to `backend`; `/(.*)` routes to `frontend`.
- **Cron:** Daily Hobby-compatible cleanup (`0 0 * * *`) at `/api/cron/cleanup` paired with opportunistic expired-blob cleanup inside Next.js `after()`.

### Vercel Project Setup Checklist

1. **Enable Fluid Compute Large Functions:** Set `VERCEL_SUPPORT_LARGE_FUNCTIONS=1` in Vercel Project Environment Variables (required because `Dockerfile.vercel` bundles LibreOffice, Tesseract, Bangla fonts, and Python OCR wheels).
2. **Set Session Secret:** Add a strong random `DOCFORGE_SESSION_SECRET` across Production/Preview environments so `df_session` HMAC cookies stay valid across serverless invocations.
3. **Attach Private Vercel Blob (Recommended for >4 MB Web Uploads):**
   - Connect a **Private** Vercel Blob store in the Vercel Storage tab (`BLOB_READ_WRITE_TOKEN`).
   - Uploads go directly from browser to Private Blob via `@vercel/blob/client` (`/api/blob/upload`), bypassing Vercel's 4.5 MB function request body limit.
   - Without `BLOB_READ_WRITE_TOKEN`, DocForge automatically falls back to `stateless_direct` mode (enforcing a `<= 4 MB` upload guard in the UI and client-side ZIP bundling).
4. **Optional Cron Protection:** Set `CRON_SECRET` in Vercel Environment Variables to authenticate `/api/cron/cleanup` requests.

---

## Desktop Installer Builds (GitHub Actions)

The workflow at `.github/workflows/desktop-release.yml` runs on tag pushes (`v*`) and manual `workflow_dispatch` triggers:

- **`windows-latest`:** Packages `apps/api/docforge_entry.py` via `uv sync --locked` + PyInstaller (`--onedir`, bundling `rapidocr_onnxruntime` & `onnxruntime` assets), builds `apps/web` (`next build` standalone), and produces:
  - `DocForge-Office-Setup-<version>.exe` (NSIS installer)
  - `DocForge-Office-Portable-<version>.exe` (portable executable)
- **`ubuntu-latest`:** Produces `DocForge-Office-<version>.AppImage`.

When triggered by a `v*` tag (for example, `git tag v1.0.0 && git push origin v1.0.0`), the release job attaches all installers directly to the GitHub Release.

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.config import Settings, get_settings
from app.models.schemas import (
    ConversionOptions,
    PreviewResponse,
    StatelessConvertJsonRequest,
    StatelessPreviewJsonRequest,
    ToolId,
)
from app.routers.inspect import fetch_url_bytes
from app.services.capabilities import detect_capabilities
from app.services.conversion_dispatcher import run_tool_conversion
from app.services.exceptions import ConversionError, NeedsPasswordError
from app.services.inspector import inspect_file_bytes
from app.services.preview import generate_preview_for_file
from app.services.session import get_or_create_session_id
from app.services.text_utils import (
    build_rfc5987_content_disposition,
    sanitize_disk_filename,
    sanitize_display_filename,
)

router = APIRouter(prefix="/stateless", tags=["stateless"])


def _compact_header_meta(
    output_filename: str,
    content_type: str,
    size_bytes: int,
    stats: dict[str, Any],
    warnings: list[str],
) -> str:
    """Serialize compact conversion metadata (<2 KB) for the X-Docforge-Meta response header."""
    compact_stats = {
        k: v
        for k, v in stats.items()
        if k != "outline_summary" and isinstance(v, (str, int, float, bool))
    }
    payload = {
        "output_filename": output_filename,
        "content_type": content_type,
        "size_bytes": size_bytes,
        "stats": compact_stats,
        "warnings": warnings[:5],
    }
    return json.dumps(payload, ensure_ascii=True)


def _stream_and_cleanup(file_path: Path, cleanup_dir: Path):
    try:
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                yield chunk
    finally:
        shutil.rmtree(cleanup_dir, ignore_errors=True)


@router.post("/convert")
async def stateless_convert(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
):
    """Single-request conversion supporting direct uploads (<=4.5 MB) or Vercel Blob URLs."""
    get_or_create_session_id(request, response, settings)
    content_type = (request.headers.get("content-type") or "").lower()

    files_data: list[tuple[str, bytes]] = []
    tool_id: ToolId
    options: ConversionOptions

    if "application/json" in content_type:
        raw_body = await request.json()
        payload = StatelessConvertJsonRequest.model_validate(raw_body)
        tool_id = payload.tool_id
        options = payload.options.model_copy(deep=True)
        if payload.password is not None:
            options.password = payload.password
        if payload.passwords is not None:
            options.passwords = payload.passwords
        total = 0
        for item in payload.files:
            data = await fetch_url_bytes(item.url, settings.max_file_bytes)
            total += len(data)
            if total > settings.max_batch_bytes:
                raise HTTPException(status_code=413, detail="Batch exceeds maximum size limit.")
            files_data.append((item.filename, data))
    else:
        form = await request.form()
        uploads = form.getlist("files") or form.getlist("file")
        if not uploads:
            raise HTTPException(status_code=400, detail="No input files provided.")
        raw_tool = form.get("tool_id")
        if not raw_tool:
            raise HTTPException(status_code=400, detail="tool_id is required.")
        tool_id = ToolId(str(raw_tool))
        raw_opts = form.get("options")
        options = (
            ConversionOptions.model_validate_json(str(raw_opts))
            if raw_opts
            else ConversionOptions()
        )
        if form.get("password"):
            options.password = str(form.get("password"))
        if form.get("passwords"):
            options.passwords = json.loads(str(form.get("passwords")))

        total = 0
        for up in uploads:
            fname = getattr(up, "filename", None) or "upload"
            data = await up.read()
            total += len(data)
            if len(data) > settings.max_file_bytes or total > settings.max_batch_bytes:
                raise HTTPException(status_code=413, detail="Upload exceeds size limit.")
            files_data.append((fname, data))

    if not files_data:
        raise HTTPException(status_code=400, detail="No files to convert.")

    for fname, data in files_data:
        ins = inspect_file_bytes(data, fname)
        if not ins.is_valid:
            return JSONResponse(
                status_code=400,
                content={
                    "code": "invalid_file",
                    "detail": ins.unsupported_reason or ins.error or "Invalid file.",
                },
            )

    tmp_dir = Path(tempfile.mkdtemp(prefix="docforge_stateless_"))
    try:
        in_dir = tmp_dir / "inputs"
        out_dir = tmp_dir / "output"
        in_dir.mkdir(parents=True, exist_ok=True)
        staged_paths: list[Path] = []
        display_names: list[str] = []
        for idx, (fname, data) in enumerate(files_data):
            disp = sanitize_display_filename(fname)
            disk = in_dir / f"{idx:02d}_{sanitize_disk_filename(disp)}"
            disk.write_bytes(data)
            staged_paths.append(disk)
            display_names.append(disp)

        caps = detect_capabilities(settings)
        out_path, out_name, mime, stats, warnings = await asyncio.to_thread(
            run_tool_conversion,
            tool_id,
            staged_paths,
            display_names,
            out_dir,
            options,
            caps,
            settings,
        )
        size_bytes = out_path.stat().st_size
        meta_header = _compact_header_meta(out_name, mime, size_bytes, stats, warnings)
        return StreamingResponse(
            _stream_and_cleanup(out_path, tmp_dir),
            media_type=mime,
            headers={
                "Content-Disposition": build_rfc5987_content_disposition(out_name),
                "X-Docforge-Meta": meta_header,
                "Cache-Control": "no-store",
            },
        )
    except NeedsPasswordError as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return JSONResponse(
            status_code=422,
            content={
                "code": "needs_password",
                "encryption_kind": exc.encryption_kind,
                "detail": exc.message,
                "file_index": exc.file_index,
            },
        )
    except (ConversionError, ValueError) as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return JSONResponse(
            status_code=400,
            content={
                "code": "conversion_error",
                "detail": str(exc),
            },
        )
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return JSONResponse(
            status_code=500,
            content={
                "code": "internal_error",
                "detail": str(exc),
            },
        )


@router.post("/preview", response_model=PreviewResponse)
async def stateless_preview(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> PreviewResponse:
    """Render page thumbnails (base64 data_url) or structured slide/doc summary for a file."""
    get_or_create_session_id(request, response, settings)
    content_type = (request.headers.get("content-type") or "").lower()

    if "application/json" in content_type:
        raw_body = await request.json()
        payload = StatelessPreviewJsonRequest.model_validate(raw_body)
        data = await fetch_url_bytes(payload.url, settings.max_file_bytes)
        filename = payload.filename
        max_pages = payload.max_pages
    else:
        form = await request.form()
        uploads = form.getlist("file") or form.getlist("files")
        if not uploads:
            raise HTTPException(status_code=400, detail="No file provided for preview.")
        upload = uploads[0]
        filename = getattr(upload, "filename", None) or "preview.pdf"
        data = await upload.read()
        if len(data) > settings.max_file_bytes:
            raise HTTPException(status_code=413, detail="File exceeds maximum size limit.")
        max_pages = int(form.get("max_pages") or 12)

    with tempfile.TemporaryDirectory(prefix="docforge_sprev_") as tmp:
        disk_path = Path(tmp) / sanitize_disk_filename(filename)
        disk_path.write_bytes(data)
        return await asyncio.to_thread(
            generate_preview_for_file,
            disk_path,
            None,
            None,
            {},
            [],
            max_pages,
            True,
        )

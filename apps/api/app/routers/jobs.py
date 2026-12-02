from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from app.config import Settings, get_settings
from app.models.schemas import (
    BatchManifest,
    BatchRecord,
    ConversionOptions,
    PreviewResponse,
    ToolId,
    UnlockRequest,
)
from app.services.job_manager import JobManager
from app.services.session import get_or_create_session_id, verify_session_id
from app.services.text_utils import build_rfc5987_content_disposition

router = APIRouter(tags=["jobs"])


def get_job_manager(request: Request) -> JobManager:
    manager: JobManager | None = getattr(request.app.state, "job_manager", None)
    if manager is None:
        manager = JobManager(get_settings())
        request.app.state.job_manager = manager
    return manager


@router.post("/batches", response_model=BatchRecord)
async def create_batch(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
) -> BatchRecord:
    """Create a session-scoped conversion batch from multipart uploads."""
    session_id = get_or_create_session_id(request, response, settings)
    form = await request.form()
    uploads = form.getlist("files") or form.getlist("file")
    if not uploads:
        raise HTTPException(status_code=400, detail="No files uploaded.")

    files_data: list[tuple[str, bytes]] = []
    for up in uploads:
        fname = getattr(up, "filename", None) or "upload"
        files_data.append((fname, await up.read()))

    raw_manifest = form.get("manifest")
    if raw_manifest:
        try:
            manifest = BatchManifest.model_validate_json(str(raw_manifest))
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Invalid manifest JSON: {exc}") from exc
    else:
        raw_tool = form.get("tool_id")
        tool_id: ToolId | None = ToolId(str(raw_tool)) if raw_tool else None
        raw_options = form.get("options")
        options = (
            ConversionOptions.model_validate_json(str(raw_options))
            if raw_options
            else ConversionOptions()
        )
        raw_password = form.get("password")
        if raw_password:
            options.password = str(raw_password)
        mode = (
            "combined"
            if tool_id in {ToolId.merge_pdf, ToolId.images_to_pdf} and len(files_data) > 1
            else "per_file"
        )
        manifest = BatchManifest(mode=mode, tool_id=tool_id, options=options)

    return await manager.create_batch(session_id, files_data, manifest)


@router.post("/jobs/{job_id}/unlock")
async def unlock_job(
    job_id: str,
    payload: UnlockRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
):
    """Validate password for a locked PDF/OOXML job and re-queue it."""
    session_id = verify_session_id(request, settings)
    ok, record = await manager.unlock_job(
        job_id=job_id,
        session_id=session_id,
        password=payload.password,
        file_index=payload.file_index,
    )
    if not ok:
        return JSONResponse(
            status_code=422,
            content={
                "code": "invalid_password",
                "detail": "Incorrect password — please try again.",
            },
        )
    return record


@router.get("/batches/{batch_id}", response_model=BatchRecord)
def get_batch(
    batch_id: str,
    request: Request,
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
) -> BatchRecord:
    """Poll batch & job statuses (session-isolated)."""
    session_id = verify_session_id(request, settings)
    return manager.get_batch(batch_id, session_id)


@router.get("/batches/{batch_id}/events")
async def batch_events(
    batch_id: str,
    request: Request,
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
) -> StreamingResponse:
    """Server-Sent Events stream for real-time batch progress."""
    session_id = verify_session_id(request, settings)
    # Validate ownership before opening SSE stream
    manager.get_batch(batch_id, session_id)
    return StreamingResponse(
        manager.subscribe_batch_events(batch_id, session_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/jobs/{job_id}/preview", response_model=PreviewResponse)
def get_job_preview(
    job_id: str,
    request: Request,
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
) -> PreviewResponse:
    """Return preview thumbnails or slide/document summary for a completed job."""
    session_id = verify_session_id(request, settings)
    return manager.get_job_preview(job_id, session_id)


@router.get("/jobs/{job_id}/preview/page/{page_num}")
def get_job_preview_page(
    job_id: str,
    page_num: int,
    request: Request,
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
) -> Response:
    """Serve a single rendered PNG page thumbnail for a completed job."""
    session_id = verify_session_id(request, settings)
    png_bytes = manager.get_job_preview_page(job_id, page_num, session_id)
    return Response(content=png_bytes, media_type="image/png")


@router.get("/jobs/{job_id}/download")
def download_job(
    job_id: str,
    request: Request,
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
) -> FileResponse:
    """Stream the converted output file with RFC 5987 UTF-8 filename."""
    session_id = verify_session_id(request, settings)
    path, filename, mime = manager.get_job_download(job_id, session_id)
    return FileResponse(
        path=path,
        media_type=mime,
        headers={"Content-Disposition": build_rfc5987_content_disposition(filename)},
    )


@router.get("/batches/{batch_id}/download-zip")
def download_batch_zip(
    batch_id: str,
    request: Request,
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
) -> FileResponse:
    """Build and stream a collision-safe ZIP archive of all completed outputs in the batch."""
    session_id = verify_session_id(request, settings)
    zip_path = manager.build_batch_zip(batch_id, session_id)
    return FileResponse(
        path=zip_path,
        media_type="application/zip",
        headers={
            "Content-Disposition": build_rfc5987_content_disposition(
                f"docforge_batch_{batch_id}.zip"
            )
        },
    )


@router.delete("/batches/{batch_id}")
def delete_batch(
    batch_id: str,
    request: Request,
    settings: Settings = Depends(get_settings),
    manager: JobManager = Depends(get_job_manager),
) -> dict[str, str]:
    """Immediately wipe all staged inputs, previews, and outputs for a batch."""
    session_id = verify_session_id(request, settings)
    manager.wipe_batch(batch_id, session_id)
    return {"status": "wiped", "batch_id": batch_id}

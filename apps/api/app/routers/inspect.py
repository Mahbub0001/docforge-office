from __future__ import annotations

from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.config import Settings, get_settings
from app.models.schemas import InspectFileResult, InspectResponse, InspectUrlRequest
from app.services.inspector import inspect_file_bytes
from app.services.session import get_or_create_session_id

router = APIRouter(tags=["inspect"])


async def fetch_url_bytes(url: str, max_bytes: int) -> bytes:
    """Safely download remote input bytes (http/https only) enforcing max_bytes."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise HTTPException(status_code=400, detail="Only http/https URLs are supported.")
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        async with client.stream("GET", url) as resp:
            if resp.status_code >= 400:
                raise HTTPException(
                    status_code=400,
                    detail=f"Failed to fetch staged file ({resp.status_code}).",
                )
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes(65536):
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB).",
                    )
                chunks.append(chunk)
            return b"".join(chunks)


@router.post("/inspect", response_model=InspectResponse)
async def inspect_files(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> InspectResponse:
    """Pre-flight inspect multipart uploads or staged Blob URLs."""
    get_or_create_session_id(request, response, settings)
    content_type = (request.headers.get("content-type") or "").lower()
    results: list[InspectFileResult] = []

    if "application/json" in content_type:
        raw_body = await request.json()
        payload = InspectUrlRequest.model_validate(raw_body)
        for item in payload.files:
            data = await fetch_url_bytes(item.url, settings.max_file_bytes)
            results.append(inspect_file_bytes(data, item.filename))
        return InspectResponse(files=results)

    form = await request.form()
    uploads = form.getlist("files") or form.getlist("file")
    if not uploads:
        raise HTTPException(status_code=400, detail="No files provided for inspection.")

    for upload in uploads:
        filename = getattr(upload, "filename", None) or "upload"
        data = await upload.read()
        if len(data) > settings.max_file_bytes:
            results.append(
                InspectFileResult(
                    filename=filename,
                    size_bytes=len(data),
                    detected_format="unknown",
                    mime_type="application/octet-stream",
                    is_valid=False,
                    error=f"File exceeds {settings.max_file_mb} MB limit.",
                )
            )
            continue
        results.append(inspect_file_bytes(data, filename))

    return InspectResponse(files=results)

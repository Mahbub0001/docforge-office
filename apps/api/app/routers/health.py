from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from app.config import Settings, get_settings
from app.models.schemas import CapabilitiesResponse
from app.services.capabilities import detect_capabilities
from app.services.session import get_or_create_session_id

router = APIRouter(tags=["health"])


@router.get("/health")
def health(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    """Liveness and runtime mode probe."""
    return {
        "status": "ok",
        "runtime": settings.resolved_runtime,
        "storage_mode": settings.resolved_storage_mode,
        "version": "0.1.0",
    }


@router.get("/capabilities", response_model=CapabilitiesResponse)
def capabilities(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> CapabilitiesResponse:
    """Probe available engines/OCR capabilities and issue an anonymous df_session cookie."""
    get_or_create_session_id(request, response, settings)
    return detect_capabilities(settings)

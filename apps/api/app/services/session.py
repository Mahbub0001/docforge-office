from __future__ import annotations

import hashlib
import hmac
import re
import secrets

from fastapi import Request, Response

from app.config import Settings

SESSION_COOKIE_NAME = "df_session"
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


def sign_session_id(session_id: str, secret: str) -> str:
    """Return an HMAC-SHA256 signed session cookie token."""
    mac = hmac.new(
        secret.encode("utf-8"),
        session_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{session_id}.{mac}"


def parse_signed_session(token: str | None, secret: str) -> str | None:
    """Validate an HMAC-SHA256 signed cookie token and return the session_id if authentic."""
    if not token or "." not in token:
        return None
    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    session_id, provided_mac = parts
    if not _SESSION_ID_RE.match(session_id) or not provided_mac:
        return None
    expected_mac = hmac.new(
        secret.encode("utf-8"),
        session_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(provided_mac, expected_mac):
        return None
    return session_id


def verify_session_id(request: Request, settings: Settings) -> str | None:
    """Extract and verify the caller's df_session cookie, or return None."""
    raw = request.cookies.get(SESSION_COOKIE_NAME)
    return parse_signed_session(raw, settings.session_secret)


def get_or_create_session_id(
    request: Request,
    response: Response,
    settings: Settings,
) -> str:
    """Return existing verified session_id or mint a new signed HttpOnly cookie."""
    existing = verify_session_id(request, settings)
    if existing:
        return existing
    session_id = secrets.token_urlsafe(24)
    signed = sign_session_id(session_id, settings.session_secret)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=signed,
        httponly=True,
        samesite="lax",
        secure=settings.is_vercel,
        path="/",
        max_age=max(3600, settings.job_ttl_seconds * 6),
    )
    return session_id

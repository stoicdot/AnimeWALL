"""Secure cookie session management, refresh rotation with reuse detection, and CSRF checks."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import secrets
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings, settings
from app.core.exceptions import APIError
from app.models.session import UserSession
from app.models.user import User
from app.services.mfa import requires_mandatory_mfa
from app.services.tokens import create_access_token

logger = logging.getLogger("app.security")


def _resolve_settings(request: Request | None, app_settings: Settings | None) -> Settings:
    if app_settings is not None:
        return app_settings
    if request is not None:
        app_obj = request.scope.get("app") if hasattr(request, "scope") else None
        state_settings = getattr(getattr(app_obj, "state", None), "settings", None)
        if state_settings is not None:
            return state_settings
    return settings


def hash_opaque_token(raw_token: str) -> str:
    """Return a SHA-256 hex digest for server-side opaque token and CSRF binding storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _normalized_origin(raw_url: str | None) -> str | None:
    if not raw_url:
        return None
    parsed = urlsplit(raw_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _allowed_csrf_origins(request: Request, app_settings: Settings) -> set[str]:
    allowed = {origin.rstrip("/").lower() for origin in app_settings.cors_origins}
    req_scheme = (request.url.scheme or "http").lower()
    req_host = request.headers.get("host") or request.url.netloc
    if req_host:
        allowed.add(f"{req_scheme}://{req_host.strip().lower()}")
        if app_settings.https_enabled:
            allowed.add(f"https://{req_host.strip().lower()}")
    return allowed


def verify_cookie_csrf(
    request: Request,
    *,
    expected_csrf_hash: str | None = None,
    app_settings: Settings | None = None,
) -> None:
    """Enforce Origin/Referer checks and session-bound CSRF cookie/header matching."""
    active = _resolve_settings(request, app_settings)
    allowed_origins = _allowed_csrf_origins(request, active)

    raw_origin = request.headers.get("origin")
    raw_referer = request.headers.get("referer")
    if raw_origin is not None:
        origin_norm = _normalized_origin(raw_origin)
        if origin_norm is None or origin_norm not in allowed_origins:
            raise APIError(
                403,
                "CSRF_ORIGIN_INVALID",
                "Cross-site request origin is not permitted.",
            )
    elif raw_referer is not None:
        referer_origin = _normalized_origin(raw_referer)
        if referer_origin is None or referer_origin not in allowed_origins:
            raise APIError(
                403,
                "CSRF_ORIGIN_INVALID",
                "Cross-site request referer is not permitted.",
            )
    elif active.is_production_like:
        raise APIError(
            403,
            "CSRF_ORIGIN_REQUIRED",
            "Missing request Origin or Referer header.",
        )

    header_csrf = (request.headers.get("x-csrf-token") or "").strip()
    cookie_csrf = (request.cookies.get(active.auth_csrf_cookie_name) or "").strip()
    if not header_csrf or not cookie_csrf or not hmac.compare_digest(header_csrf, cookie_csrf):
        raise APIError(
            403,
            "CSRF_TOKEN_INVALID",
            "Missing or invalid CSRF token.",
        )

    if expected_csrf_hash is not None:
        presented_hash = hash_opaque_token(header_csrf)
        if not hmac.compare_digest(presented_hash, expected_csrf_hash):
            raise APIError(
                403,
                "CSRF_TOKEN_INVALID",
                "CSRF token does not match the active session.",
            )


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str,
    app_settings: Settings | None = None,
) -> None:
    """Attach hardened access, refresh, and readable CSRF cookies to the HTTP response."""
    active = app_settings or settings
    secure = active.effective_cookie_secure
    access_max_age = active.jwt_access_token_expire_minutes * 60
    refresh_max_age = active.jwt_refresh_token_expire_days * 86400
    cookie_domain = active.cookie_domain or None

    response.set_cookie(
        key=active.auth_access_cookie_name,
        value=access_token,
        max_age=access_max_age,
        path="/",
        domain=cookie_domain,
        secure=secure,
        httponly=True,
        samesite=active.cookie_samesite_access,
    )
    response.set_cookie(
        key=active.auth_refresh_cookie_name,
        value=refresh_token,
        max_age=refresh_max_age,
        path=f"{active.api_prefix}/auth",
        domain=cookie_domain,
        secure=secure,
        httponly=True,
        samesite=active.cookie_samesite_refresh,
    )
    response.set_cookie(
        key=active.auth_csrf_cookie_name,
        value=csrf_token,
        max_age=refresh_max_age,
        path="/",
        domain=cookie_domain,
        secure=secure,
        httponly=False,
        samesite=active.cookie_samesite_access,
    )


def clear_auth_cookies(
    response: Response,
    *,
    app_settings: Settings | None = None,
) -> None:
    """Clear access, refresh, and CSRF cookies cleanly across matching paths."""
    active = app_settings or settings
    secure = active.effective_cookie_secure
    cookie_domain = active.cookie_domain or None

    response.delete_cookie(
        key=active.auth_access_cookie_name,
        path="/",
        domain=cookie_domain,
        secure=secure,
        httponly=True,
        samesite=active.cookie_samesite_access,
    )
    response.delete_cookie(
        key=active.auth_refresh_cookie_name,
        path=f"{active.api_prefix}/auth",
        domain=cookie_domain,
        secure=secure,
        httponly=True,
        samesite=active.cookie_samesite_refresh,
    )
    response.delete_cookie(
        key=active.auth_csrf_cookie_name,
        path="/",
        domain=cookie_domain,
        secure=secure,
        httponly=False,
        samesite=active.cookie_samesite_access,
    )


async def issue_auth_session(
    session: AsyncSession,
    user: User,
    response: Response,
    *,
    request: Request | None = None,
    family_id: UUID | None = None,
    mfa_verified_at: datetime | None = None,
    app_settings: Settings | None = None,
    now: datetime | None = None,
) -> tuple[UserSession, str]:
    """Create a DB-backed opaque refresh session and emit cookies; returns (session_row, csrf_token)."""
    active = _resolve_settings(request, app_settings)
    current_time = now or datetime.now(timezone.utc)
    if (getattr(user, "mfa_enabled", False) or requires_mandatory_mfa(getattr(user, "role", None))) and mfa_verified_at is None:
        raise APIError(403, "MFA_REQUIRED", "Multi-factor authentication verification is required before creating a session.")
    raw_refresh = secrets.token_urlsafe(48)
    raw_csrf = secrets.token_urlsafe(32)
    refresh_hash = hash_opaque_token(raw_refresh)
    csrf_hash = hash_opaque_token(raw_csrf)
    session_id = uuid4()
    resolved_family = family_id or uuid4()

    db_session = UserSession(
        id=session_id,
        user_id=user.id,
        family_id=resolved_family,
        token_hash=refresh_hash,
        csrf_token_hash=csrf_hash,
        token_version=user.token_version,
        expires_at=current_time + timedelta(days=active.jwt_refresh_token_expire_days),
        last_used_at=current_time,
        mfa_verified_at=mfa_verified_at,
    )
    session.add(db_session)
    commit = getattr(session, "commit", None)
    if commit is not None:
        await commit()
    else:
        await session.flush()

    access_token = create_access_token(
        subject=user.id,
        token_version=user.token_version,
        session_id=session_id,
        csrf_hash=csrf_hash,
        mfa_verified_at=mfa_verified_at,
    )
    set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=raw_refresh,
        csrf_token=raw_csrf,
        app_settings=active,
    )
    return db_session, raw_csrf


async def rotate_refresh_session(
    session: AsyncSession,
    request: Request,
    response: Response,
    *,
    app_settings: Settings | None = None,
    now: datetime | None = None,
) -> tuple[User, str]:
    """Validate CSRF + opaque refresh token, detect reuse, and rotate into a new session."""
    active = _resolve_settings(request, app_settings)
    current_time = now or datetime.now(timezone.utc)

    verify_cookie_csrf(request, app_settings=active)

    raw_refresh = (request.cookies.get(active.auth_refresh_cookie_name) or "").strip()
    if not raw_refresh:
        clear_auth_cookies(response, app_settings=active)
        raise APIError(401, "INVALID_REFRESH_TOKEN", "Refresh session cookie is missing.")

    token_digest = hash_opaque_token(raw_refresh)
    existing = await session.scalar(
        select(UserSession)
        .options(selectinload(UserSession.user))
        .where(UserSession.token_hash == token_digest)
    )
    if existing is None:
        clear_auth_cookies(response, app_settings=active)
        raise APIError(401, "INVALID_REFRESH_TOKEN", "Refresh session is invalid or expired.")

    verify_cookie_csrf(
        request,
        expected_csrf_hash=existing.csrf_token_hash,
        app_settings=active,
    )

    if existing.replaced_by_session_id is not None or existing.revoked_at is not None:
        # Refresh token reuse detected -> revoke every token in the session family.
        await session.execute(
            update(UserSession)
            .where(
                UserSession.family_id == existing.family_id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=current_time, revocation_reason="refresh_token_reuse")
        )
        await session.commit()
        clear_auth_cookies(response, app_settings=active)
        logger.warning(
            "Refresh token reuse detected; session family revoked.",
            extra={
                "event": "security.refresh_token_reuse",
                "context": {"user_id": str(existing.user_id), "family_id": str(existing.family_id)},
            },
        )
        raise APIError(
            401,
            "SESSION_REVOKED",
            "Session was revoked due to detected token reuse.",
        )

    user = existing.user
    if (
        existing.expires_at <= current_time
        or user is None
        or not user.is_active
        or existing.token_version != user.token_version
        or (
            (getattr(user, "mfa_enabled", False) or requires_mandatory_mfa(getattr(user, "role", None)))
            and (not getattr(user, "mfa_enabled", False) or getattr(existing, "mfa_verified_at", None) is None)
        )
    ):
        existing.revoked_at = current_time
        existing.revocation_reason = "expired_or_invalid"
        await session.commit()
        clear_auth_cookies(response, app_settings=active)
        raise APIError(401, "SESSION_EXPIRED", "Your session has expired. Please sign in again.")

    preserved_mfa_at = getattr(existing, "mfa_verified_at", None)
    new_session_id = uuid4()
    raw_new_refresh = secrets.token_urlsafe(48)
    raw_new_csrf = secrets.token_urlsafe(32)
    new_csrf_hash = hash_opaque_token(raw_new_csrf)
    new_session = UserSession(
        id=new_session_id,
        user_id=user.id,
        family_id=existing.family_id,
        token_hash=hash_opaque_token(raw_new_refresh),
        csrf_token_hash=new_csrf_hash,
        token_version=user.token_version,
        expires_at=current_time + timedelta(days=active.jwt_refresh_token_expire_days),
        last_used_at=current_time,
        mfa_verified_at=preserved_mfa_at,
    )
    existing.replaced_by_session_id = new_session_id
    existing.revoked_at = current_time
    existing.revocation_reason = "rotated"
    existing.last_used_at = current_time
    session.add(new_session)
    await session.commit()

    access_token = create_access_token(
        subject=user.id,
        token_version=user.token_version,
        session_id=new_session_id,
        csrf_hash=new_csrf_hash,
        mfa_verified_at=preserved_mfa_at,
    )
    set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=raw_new_refresh,
        csrf_token=raw_new_csrf,
        app_settings=active,
    )
    return user, raw_new_csrf


async def revoke_user_session(
    session: AsyncSession,
    *,
    user: User,
    session_id_claim: str | None = None,
    raw_refresh: str | None = None,
    now: datetime | None = None,
) -> None:
    """Revoke the user's current session family and bump token_version for immediate access revocation."""
    current_time = now or datetime.now(timezone.utc)
    user.token_version += 1

    family_ids: set[UUID] = set()
    if session_id_claim:
        try:
            sid_uuid = UUID(session_id_claim)
            found_by_id = await session.scalar(select(UserSession).where(UserSession.id == sid_uuid))
            if found_by_id is not None:
                family_ids.add(found_by_id.family_id)
        except ValueError:
            pass
    if raw_refresh:
        digest = hash_opaque_token(raw_refresh)
        found_by_hash = await session.scalar(select(UserSession).where(UserSession.token_hash == digest))
        if found_by_hash is not None:
            family_ids.add(found_by_hash.family_id)

    if family_ids:
        await session.execute(
            update(UserSession)
            .where(UserSession.family_id.in_(family_ids), UserSession.revoked_at.is_(None))
            .values(revoked_at=current_time, revocation_reason="logout")
        )

    await session.commit()

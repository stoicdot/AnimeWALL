"""Reusable FastAPI dependencies for database, cookie/Bearer auth, and CSRF enforcement."""
from __future__ import annotations

from datetime import datetime, timezone
import inspect
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import APIError
from app.database import get_db
from app.models.session import UserSession
from app.models.user import User
from app.services.mfa import requires_mandatory_mfa
from app.services.permissions import get_effective_permissions_for_user
from app.services.rbac import ADMIN_ACCESS_ROLES, PRIVILEGED_ROLES, record_denied_privileged_action
from app.services.sessions import verify_cookie_csrf
from app.services.tokens import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


async def _authenticate_request(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    session: AsyncSession,
    *,
    required: bool,
) -> User | None:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    cookie_token = (request.cookies.get(settings.auth_access_cookie_name) or "").strip()
    raw_auth_header = request.headers.get("authorization")
    if credentials is not None:
        if credentials.scheme.lower() != "bearer" or not credentials.credentials.strip():
            raise unauthorized
        raw_token = credentials.credentials.strip()
        auth_via = "bearer"
    elif raw_auth_header is not None:
        # Explicit Authorization header must not silently fall back to ambient cookies.
        raise unauthorized
    elif cookie_token:
        raw_token = cookie_token
        auth_via = "cookie"
    else:
        if required:
            raise unauthorized
        return None

    payload = decode_access_token(raw_token)
    if payload is None:
        raise unauthorized

    try:
        user_id = UUID(payload["sub"])
    except (ValueError, TypeError):
        raise unauthorized from None

    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        raise unauthorized

    if user.token_version != payload["token_version"]:
        raise unauthorized

    db_session: UserSession | None = None
    if auth_via == "cookie":
        sid_raw = payload.get("sid")
        if isinstance(sid_raw, str):
            try:
                sid_uuid = UUID(sid_raw)
            except ValueError:
                raise unauthorized from None
            db_session = await session.scalar(
                select(UserSession).where(UserSession.id == sid_uuid)
            )
            now = datetime.now(timezone.utc)
            if (
                db_session is None
                or db_session.user_id != user.id
                or db_session.revoked_at is not None
                or db_session.expires_at <= now
                or db_session.token_version != user.token_version
            ):
                raise unauthorized

        if request.method.upper() in _UNSAFE_METHODS:
            verify_cookie_csrf(
                request,
                expected_csrf_hash=payload.get("csrf_h"),
            )

    if getattr(user, "mfa_enabled", False) or requires_mandatory_mfa(getattr(user, "role", None)):
        if (
            not getattr(user, "mfa_enabled", False)
            or payload.get("mfa") is not True
            or not isinstance(payload.get("mfa_at"), int)
            or isinstance(payload.get("mfa_at"), bool)
            or (auth_via == "cookie" and db_session is not None and getattr(db_session, "mfa_verified_at", None) is None)
        ):
            raise APIError(
                403,
                "MFA_REQUIRED",
                "Multi-factor authentication is required for this account.",
            )

    request.state.auth_claims = payload
    request.state.auth_session = db_session
    request.state.auth_via = auth_via
    request.state.effective_permissions = await get_effective_permissions_for_user(session, user)
    return user


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_db),
) -> User:
    """Return the authenticated active user via HttpOnly cookie (or Bearer for non-browser clients)."""
    user = await _authenticate_request(request, credentials, session, required=True)
    assert user is not None
    return user


async def get_current_staff(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> User:
    """Allow access only to authenticated active MFA-verified privileged staff."""
    if current_user.role not in PRIVILEGED_ROLES:
        await record_denied_privileged_action(
            session,
            actor=current_user,
            required_permission="staff:access",
            request_path=request.url.path,
            request_method=request.method,
            request_id=request.headers.get("X-Request-Id"),
            reason="Non-staff user attempted staff endpoint",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Staff access required.",
        )
    return current_user


async def get_current_admin(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> User:
    """Allow access only to authenticated owner or administrator users."""
    if current_user.role not in ADMIN_ACCESS_ROLES:
        await record_denied_privileged_action(
            session,
            actor=current_user,
            required_permission="admin:access",
            request_path=request.url.path,
            request_method=request.method,
            request_id=request.headers.get("X-Request-Id"),
            reason=f"Role '{current_user.role}' denied admin route",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required.",
        )
    return current_user


async def get_current_owner(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> User:
    """Allow access only to authenticated active owner accounts."""
    if current_user.role != "owner":
        await record_denied_privileged_action(
            session,
            actor=current_user,
            required_permission="owner:access",
            request_path=request.url.path,
            request_method=request.method,
            request_id=request.headers.get("X-Request-Id"),
            reason=f"Role '{current_user.role}' denied owner-only endpoint",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Owner access required.",
        )
    return current_user


def require_permission(permission: str):
    """FastAPI dependency enforcing an exact backend permission key with audit logging."""

    async def _resolve_actor_with_test_overrides(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None,
        session: AsyncSession,
    ) -> User:
        overrides = getattr(getattr(request, "app", None), "dependency_overrides", {}) or {}
        if get_current_user in overrides:
            actor = overrides[get_current_user]()
            if inspect.isawaitable(actor):
                actor = await actor
            assert actor is not None
            return actor

        cookie_token = (request.cookies.get(settings.auth_access_cookie_name) or "").strip()
        raw_auth = request.headers.get("authorization")
        if credentials is None and raw_auth is None and not cookie_token and get_current_admin in overrides:
            actor = overrides[get_current_admin]()
            if inspect.isawaitable(actor):
                actor = await actor
            assert actor is not None
            return actor

        actor = await _authenticate_request(request, credentials, session, required=True)
        assert actor is not None
        return actor

    async def _permission_dependency(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
        session: AsyncSession = Depends(get_db),
    ) -> User:
        current_user = await _resolve_actor_with_test_overrides(request, credentials, session)
        effective = getattr(request.state, "effective_permissions", None)
        if effective is None:
            effective = await get_effective_permissions_for_user(session, current_user)
            request.state.effective_permissions = effective
        if permission not in effective:
            await record_denied_privileged_action(
                session,
                actor=current_user,
                required_permission=permission,
                request_path=request.url.path,
                request_method=request.method,
                request_id=request.headers.get("X-Request-Id"),
                reason=f"Role '{current_user.role}' lacks permission '{permission}'",
            )
            raise APIError(
                403,
                "INSUFFICIENT_PERMISSIONS",
                f"Permission '{permission}' is required for this operation.",
            )
        return current_user

    return _permission_dependency


def _resolve_verified_mfa_timestamp(request: Request) -> datetime | None:
    claims = getattr(request.state, "auth_claims", None)
    if not isinstance(claims, dict):
        return None
    if claims.get("mfa") is not True:
        return None
    raw_ts = claims.get("mfa_at")
    if not isinstance(raw_ts, int) or isinstance(raw_ts, bool):
        return None
    jwt_mfa_at = datetime.fromtimestamp(raw_ts, tz=timezone.utc)
    auth_session = getattr(request.state, "auth_session", None)
    sess_mfa_at = getattr(auth_session, "mfa_verified_at", None) if auth_session is not None else None
    if sess_mfa_at is not None:
        if sess_mfa_at.tzinfo is None:
            sess_mfa_at = sess_mfa_at.replace(tzinfo=timezone.utc)
        return min(jwt_mfa_at, sess_mfa_at)
    return jwt_mfa_at


async def require_step_up_mfa(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> User:
    """Require recent TOTP/recovery verification for sensitive security mutations."""
    if not getattr(current_user, "mfa_enabled", False):
        raise APIError(
            403,
            "MFA_REQUIRED",
            "Multi-factor authentication must be enabled for sensitive security actions.",
        )
    verified_at = _resolve_verified_mfa_timestamp(request)
    if verified_at is None:
        raise APIError(
            403,
            "STEP_UP_MFA_REQUIRED",
            "Recent MFA verification is required for this sensitive security action.",
        )
    now = datetime.now(timezone.utc)
    age_seconds = (now - verified_at).total_seconds()
    if age_seconds < -30 or age_seconds > settings.mfa_step_up_max_age_seconds:
        raise APIError(
            403,
            "STEP_UP_MFA_REQUIRED",
            "MFA verification has expired for this sensitive action; re-verify your code.",
        )
    return current_user


async def get_optional_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_db),
) -> User | None:
    """Return an authenticated user when credentials exist; guests are allowed otherwise."""
    return await _authenticate_request(request, credentials, session, required=False)


__all__ = [
    "get_db",
    "get_current_user",
    "get_current_staff",
    "get_current_admin",
    "get_current_owner",
    "require_permission",
    "require_step_up_mfa",
    "get_optional_current_user",
]

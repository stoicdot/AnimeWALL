"""Reusable FastAPI dependencies for database, cookie/Bearer auth, and CSRF enforcement."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database import get_db
from app.models.session import UserSession
from app.models.user import User
from app.services.rbac import ADMIN_ACCESS_ROLES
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
    if cookie_token:
        raw_token = cookie_token
        auth_via = "cookie"
    elif credentials is not None:
        if credentials.scheme.lower() != "bearer":
            raise unauthorized
        raw_token = credentials.credentials
        auth_via = "bearer"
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


async def get_current_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Allow access only to authenticated owner or administrator users."""
    if current_user.role not in ADMIN_ACCESS_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required.",
        )
    return current_user


async def get_current_owner(
    current_user: User = Depends(get_current_user),
) -> User:
    """Allow access only to authenticated active owner accounts."""
    if current_user.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Owner access required.",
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
    "get_current_admin",
    "get_current_owner",
    "get_optional_current_user",
]

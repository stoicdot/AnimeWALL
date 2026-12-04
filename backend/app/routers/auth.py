"""Authentication endpoints using HttpOnly cookie sessions, opaque refresh rotation, and CSRF."""
from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database import get_db
from app.dependencies import get_current_user, get_optional_current_user
from app.models.session import UserSession
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    AuthTokenData,
    AuthUser,
    AuthUserResponse,
    LoginRequest,
    RegisterRequest,
)
from app.services.auth import authenticate_user, register_user
from app.services.rate_limit import (
    enforce_login_rate_limit,
    enforce_refresh_rate_limit,
    enforce_register_rate_limit,
)
from app.services.sessions import (
    clear_auth_cookies,
    hash_opaque_token,
    issue_auth_session,
    revoke_user_session,
    rotate_refresh_session,
    verify_cookie_csrf,
)
from app.services.tokens import decode_access_token

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new AnimeWall account",
)
async def register(
    request: Request,
    response: Response,
    payload: RegisterRequest,
    session: AsyncSession = Depends(get_db),
) -> AuthResponse:
    await enforce_register_rate_limit(request)
    user = await register_user(
        session,
        username=payload.username,
        email=str(payload.email),
        password=payload.password.get_secret_value(),
    )
    _, csrf_token = await issue_auth_session(session, user, response, request=request)
    return AuthResponse(
        data=AuthTokenData(
            token_type="cookie",
            expires_in=settings.jwt_access_token_expire_minutes * 60,
            user=AuthUser.model_validate(user),
            csrf_token=csrf_token,
        )
    )


@router.post("/login", response_model=AuthResponse, summary="Log in to an AnimeWall account")
async def login(
    request: Request,
    response: Response,
    payload: LoginRequest,
    session: AsyncSession = Depends(get_db),
) -> AuthResponse:
    await enforce_login_rate_limit(request, str(payload.email))
    user = await authenticate_user(
        session,
        email=str(payload.email),
        password=payload.password.get_secret_value(),
    )
    _, csrf_token = await issue_auth_session(session, user, response, request=request)
    return AuthResponse(
        data=AuthTokenData(
            token_type="cookie",
            expires_in=settings.jwt_access_token_expire_minutes * 60,
            user=AuthUser.model_validate(user),
            csrf_token=csrf_token,
        )
    )


@router.post(
    "/refresh",
    response_model=AuthResponse,
    summary="Rotate the HttpOnly refresh session and issue fresh cookies",
)
async def refresh_session(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> AuthResponse:
    await enforce_refresh_rate_limit(request)
    user, csrf_token = await rotate_refresh_session(session, request, response)
    return AuthResponse(
        data=AuthTokenData(
            token_type="cookie",
            expires_in=settings.jwt_access_token_expire_minutes * 60,
            user=AuthUser.model_validate(user),
            csrf_token=csrf_token,
        )
    )


@router.get("/me", response_model=AuthUserResponse, summary="Get the authenticated user")
async def read_current_user(current_user: User = Depends(get_current_user)) -> AuthUserResponse:
    return AuthUserResponse(data=AuthUser.model_validate(current_user, from_attributes=True))


@router.post("/logout", status_code=status.HTTP_200_OK, summary="Invalidate the current session")
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> dict[str, object]:
    access_cookie = (request.cookies.get(settings.auth_access_cookie_name) or "").strip()
    refresh_cookie = (request.cookies.get(settings.auth_refresh_cookie_name) or "").strip()

    if current_user is None and refresh_cookie:
        # Handle expired access cookie gracefully while still verifying CSRF against DB session.
        digest = hash_opaque_token(refresh_cookie)
        db_sess = await session.scalar(select(UserSession).where(UserSession.token_hash == digest))
        verify_cookie_csrf(
            request,
            expected_csrf_hash=db_sess.csrf_token_hash if db_sess else None,
        )
        if db_sess is not None:
            owner = await session.scalar(select(User).where(User.id == db_sess.user_id))
            if owner is not None:
                await revoke_user_session(
                    session,
                    user=owner,
                    session_id_claim=str(db_sess.id),
                    raw_refresh=refresh_cookie,
                )
        clear_auth_cookies(response)
        return {"data": {"logged_out": True}}

    if current_user is None:
        raise_unauth = HTTPException_for_logout()
        raise raise_unauth

    session_id_claim: str | None = None
    if access_cookie:
        claims = decode_access_token(access_cookie)
        if claims and isinstance(claims.get("sid"), str):
            session_id_claim = claims["sid"]

    await revoke_user_session(
        session,
        user=current_user,
        session_id_claim=session_id_claim,
        raw_refresh=refresh_cookie or None,
    )
    clear_auth_cookies(response)
    return {"data": {"logged_out": True}}


def HTTPException_for_logout():
    from fastapi import HTTPException

    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )

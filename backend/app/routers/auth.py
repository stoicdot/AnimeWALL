"""Authentication endpoints using HttpOnly cookie sessions, mandatory staff TOTP MFA, and CSRF."""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import APIError
from app.database import get_db
from app.dependencies import (
    get_current_user,
    get_optional_current_user,
    require_step_up_mfa,
)
from app.models.session import UserSession
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    AuthTokenData,
    AuthUser,
    AuthUserResponse,
    LoginRequest,
    MfaEnrollBeginRequest,
    MfaEnrollVerifyRequest,
    MfaStepUpRequest,
    MfaVerifyRequest,
    RegisterRequest,
)
from app.services.auth import authenticate_user, register_user
from app.services.mfa import (
    build_otpauth_uri,
    consume_recovery_code,
    encrypt_totp_secret,
    generate_totp_secret,
    issue_recovery_codes,
    record_mfa_audit_log,
    requires_mandatory_mfa,
    reset_user_mfa,
    verify_totp_for_user,
)
from app.services.permissions import get_effective_permissions_for_user
from app.services.rate_limit import (
    enforce_login_rate_limit,
    enforce_mfa_rate_limit,
    enforce_refresh_rate_limit,
    enforce_register_rate_limit,
)
from app.services.rbac import revoke_all_user_sessions
from app.services.sessions import (
    clear_auth_cookies,
    hash_opaque_token,
    issue_auth_session,
    revoke_user_session,
    rotate_refresh_session,
    set_auth_cookies,
    verify_cookie_csrf,
)
from app.services.tokens import (
    create_access_token,
    create_mfa_challenge_token,
    decode_access_token,
    decode_mfa_challenge_token,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


async def _build_auth_user(session: AsyncSession, user: User) -> AuthUser:
    effective = await get_effective_permissions_for_user(session, user)
    role_val = str(getattr(user, "role", "user"))
    return AuthUser(
        id=user.id,
        username=user.username,
        email=user.email,
        role=role_val,  # type: ignore[arg-type]
        mfa_enabled=bool(getattr(user, "mfa_enabled", False)),
        dashboard_scope=role_val,  # type: ignore[arg-type]
        permissions=sorted(effective),
    )


async def _resolve_user_from_mfa_challenge(
    session: AsyncSession,
    challenge_token: str,
    *,
    expected_purpose: str,
) -> User:
    claims = decode_mfa_challenge_token(challenge_token, expected_purpose=expected_purpose)
    if claims is None:
        raise APIError(401, "INVALID_MFA_CHALLENGE", "MFA challenge is invalid or expired.")
    try:
        user_id = UUID(claims["sub"])
    except ValueError:
        raise APIError(401, "INVALID_MFA_CHALLENGE", "MFA challenge subject is invalid.") from None
    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active or user.token_version != claims["token_version"]:
        raise APIError(401, "INVALID_MFA_CHALLENGE", "MFA challenge is no longer valid.")
    return user


async def _verify_second_factor(
    session: AsyncSession,
    *,
    user: User,
    otp_code: str | None,
    recovery_code: str | None,
    now: datetime,
) -> str:
    has_otp = bool(otp_code and otp_code.strip())
    has_recovery = bool(recovery_code and recovery_code.strip())
    if has_otp == has_recovery:
        raise APIError(422, "MFA_CODE_REQUIRED", "Provide either an otp_code or a single-use recovery_code.")

    if has_otp:
        ok, err_code = verify_totp_for_user(user, otp_code or "", now=now)
        if not ok:
            if err_code == "OTP_REPLAYED":
                raise APIError(401, "MFA_CODE_REPLAYED", "This verification code has already been used.")
            raise APIError(401, err_code or "INVALID_MFA_CODE", "Invalid verification code.")
        return "mfa.verified"

    consumed = await consume_recovery_code(session, user, recovery_code or "", now=now)
    if not consumed:
        raise APIError(401, "INVALID_RECOVERY_CODE", "Invalid or already used recovery code.")
    return "mfa.recovery_code_used"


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
    auth_user = await _build_auth_user(session, user)
    return AuthResponse(
        data=AuthTokenData(
            token_type="cookie",
            expires_in=settings.jwt_access_token_expire_minutes * 60,
            user=auth_user,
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

    if getattr(user, "mfa_enabled", False) or requires_mandatory_mfa(getattr(user, "role", None)):
        clear_auth_cookies(response)
        mfa_status = "verify" if getattr(user, "mfa_enabled", False) else "enrollment_required"
        purpose = "verify" if getattr(user, "mfa_enabled", False) else "enroll"
        challenge_token = create_mfa_challenge_token(
            subject=user.id,
            token_version=user.token_version,
            purpose=purpose,
        )
        auth_user = await _build_auth_user(session, user)
        return AuthResponse(
            data=AuthTokenData(
                token_type="mfa_required",
                expires_in=settings.mfa_challenge_expire_seconds,
                user=auth_user,
                mfa_required=True,
                mfa_status=mfa_status,
                challenge_token=challenge_token,
            )
        )

    _, csrf_token = await issue_auth_session(session, user, response, request=request)
    auth_user = await _build_auth_user(session, user)
    return AuthResponse(
        data=AuthTokenData(
            token_type="cookie",
            expires_in=settings.jwt_access_token_expire_minutes * 60,
            user=auth_user,
            csrf_token=csrf_token,
        )
    )


@router.post("/mfa/enroll/begin", summary="Begin TOTP MFA enrollment using an enrollment challenge or session")
async def begin_mfa_enrollment(
    request: Request,
    payload: MfaEnrollBeginRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> dict[str, object]:
    if payload.challenge_token:
        target = await _resolve_user_from_mfa_challenge(
            session,
            payload.challenge_token,
            expected_purpose="enroll",
        )
        if getattr(target, "mfa_enabled", False):
            raise APIError(409, "MFA_ALREADY_ENABLED", "MFA is already active; re-enrollment requires step-up auth.")
        actor_role = str(target.role)
    elif current_user is not None:
        if getattr(current_user, "mfa_enabled", False):
            await require_step_up_mfa(request, current_user)
        target = current_user
        actor_role = str(current_user.role)
    else:
        raise APIError(401, "AUTHENTICATION_REQUIRED", "An active session or MFA enrollment challenge is required.")

    await enforce_mfa_rate_limit(request, target.id)

    raw_secret = generate_totp_secret()
    target.mfa_pending_secret_encrypted = encrypt_totp_secret(raw_secret)
    record_mfa_audit_log(
        session,
        actor=target,
        actor_role=actor_role,
        target=target,
        action="mfa.enrollment_initiated",
        before_mfa_enabled=bool(getattr(target, "mfa_enabled", False)),
        after_mfa_enabled=bool(getattr(target, "mfa_enabled", False)),
        before_token_version=int(target.token_version),
        after_token_version=int(target.token_version),
        request_id=request.headers.get("X-Request-Id"),
        reason="TOTP enrollment secret provisioned",
    )
    await session.commit()

    return {
        "data": {
            "secret": raw_secret,
            "otpauth_uri": build_otpauth_uri(target, raw_secret),
            "issuer": settings.mfa_issuer_name,
            "digits": 6,
            "period_seconds": 30,
        }
    }


@router.post("/mfa/enroll/verify", response_model=AuthResponse, summary="Verify pending TOTP setup and issue recovery codes")
async def verify_mfa_enrollment(
    request: Request,
    response: Response,
    payload: MfaEnrollVerifyRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> AuthResponse:
    if payload.challenge_token:
        target = await _resolve_user_from_mfa_challenge(
            session,
            payload.challenge_token,
            expected_purpose="enroll",
        )
    elif current_user is not None:
        target = current_user
    else:
        raise APIError(401, "AUTHENTICATION_REQUIRED", "An active session or MFA enrollment challenge is required.")

    await enforce_mfa_rate_limit(request, target.id)

    pending_cipher = getattr(target, "mfa_pending_secret_encrypted", None)
    if not pending_cipher:
        raise APIError(409, "MFA_ENROLLMENT_NOT_STARTED", "No pending MFA enrollment secret found.")

    now = datetime.now(timezone.utc)
    ok, err_code = verify_totp_for_user(
        target,
        payload.otp_code,
        encrypted_secret=pending_cipher,
        now=now,
    )
    if not ok:
        await session.commit()
        if err_code == "OTP_REPLAYED":
            raise APIError(401, "MFA_CODE_REPLAYED", "This verification code has already been used.")
        raise APIError(401, err_code or "INVALID_MFA_CODE", "Invalid authenticator code.")

    before_mfa = bool(getattr(target, "mfa_enabled", False))
    before_ver = int(target.token_version)
    target.mfa_secret_encrypted = pending_cipher
    target.mfa_pending_secret_encrypted = None
    target.mfa_enabled = True
    target.mfa_enrolled_at = now

    recovery_codes = await issue_recovery_codes(session, target)
    await revoke_all_user_sessions(session, target, reason="mfa_enrolled", now=now)
    record_mfa_audit_log(
        session,
        actor=target,
        actor_role=str(target.role),
        target=target,
        action="mfa.enrolled",
        before_mfa_enabled=before_mfa,
        after_mfa_enabled=True,
        before_token_version=before_ver,
        after_token_version=int(target.token_version),
        request_id=request.headers.get("X-Request-Id"),
        reason="TOTP MFA enrolled and recovery codes issued",
    )

    _, csrf_token = await issue_auth_session(
        session,
        target,
        response,
        request=request,
        mfa_verified_at=now,
        now=now,
    )
    auth_user = await _build_auth_user(session, target)
    return AuthResponse(
        data=AuthTokenData(
            token_type="cookie",
            expires_in=settings.jwt_access_token_expire_minutes * 60,
            user=auth_user,
            csrf_token=csrf_token,
            mfa_verified=True,
            recovery_codes=recovery_codes,
        )
    )


@router.post("/mfa/verify", response_model=AuthResponse, summary="Verify MFA challenge or active session with OTP or recovery code")
async def verify_mfa_login(
    request: Request,
    response: Response,
    payload: MfaVerifyRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> AuthResponse:
    now = datetime.now(timezone.utc)
    is_login_challenge = payload.challenge_token is not None

    if is_login_challenge:
        target = await _resolve_user_from_mfa_challenge(
            session,
            payload.challenge_token or "",
            expected_purpose="verify",
        )
    elif current_user is not None:
        target = current_user
    else:
        raise APIError(401, "AUTHENTICATION_REQUIRED", "An active session or MFA challenge token is required.")

    await enforce_mfa_rate_limit(request, target.id)
    if not getattr(target, "mfa_enabled", False) or not getattr(target, "mfa_secret_encrypted", None):
        raise APIError(409, "MFA_NOT_ENROLLED", "MFA is not enrolled for this account.")

    audit_action = await _verify_second_factor(
        session,
        user=target,
        otp_code=payload.otp_code,
        recovery_code=payload.recovery_code,
        now=now,
    )

    record_mfa_audit_log(
        session,
        actor=target,
        actor_role=str(target.role),
        target=target,
        action=audit_action,
        before_mfa_enabled=True,
        after_mfa_enabled=True,
        before_token_version=int(target.token_version),
        after_token_version=int(target.token_version),
        request_id=request.headers.get("X-Request-Id"),
        reason="Login challenge verified" if is_login_challenge else "Step-up verification completed",
    )

    if is_login_challenge:
        _, csrf_token = await issue_auth_session(
            session,
            target,
            response,
            request=request,
            mfa_verified_at=now,
            now=now,
        )
    else:
        # Refresh existing session's MFA verification timestamp cleanly.
        auth_session = getattr(request.state, "auth_session", None)
        auth_claims = getattr(request.state, "auth_claims", None) or {}
        if auth_session is not None:
            auth_session.mfa_verified_at = now
            auth_session.last_used_at = now
            raw_csrf = (request.cookies.get(settings.auth_csrf_cookie_name) or "").strip()
            new_access = create_access_token(
                subject=target.id,
                token_version=target.token_version,
                session_id=auth_session.id,
                csrf_hash=auth_claims.get("csrf_h"),
                mfa_verified_at=now,
            )
            refresh_val = (request.cookies.get(settings.auth_refresh_cookie_name) or "").strip()
            if refresh_val and raw_csrf:
                set_auth_cookies(
                    response,
                    access_token=new_access,
                    refresh_token=refresh_val,
                    csrf_token=raw_csrf,
                )
            csrf_token = raw_csrf or None
        else:
            csrf_token = None
        await session.commit()

    auth_user = await _build_auth_user(session, target)
    return AuthResponse(
        data=AuthTokenData(
            token_type="cookie",
            expires_in=settings.jwt_access_token_expire_minutes * 60,
            user=auth_user,
            csrf_token=csrf_token,
            mfa_verified=True,
        )
    )


@router.post("/mfa/step-up", summary="Re-verify MFA on an active session for sensitive security actions")
async def step_up_mfa(
    request: Request,
    response: Response,
    payload: MfaStepUpRequest,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    await enforce_mfa_rate_limit(request, current_user.id)
    now = datetime.now(timezone.utc)
    if not getattr(current_user, "mfa_enabled", False) or not getattr(current_user, "mfa_secret_encrypted", None):
        raise APIError(409, "MFA_NOT_ENROLLED", "MFA is not enrolled for this account.")

    audit_action = await _verify_second_factor(
        session,
        user=current_user,
        otp_code=payload.otp_code,
        recovery_code=payload.recovery_code,
        now=now,
    )
    auth_session = getattr(request.state, "auth_session", None)
    auth_claims = getattr(request.state, "auth_claims", None) or {}
    if auth_session is not None:
        auth_session.mfa_verified_at = now
        auth_session.last_used_at = now
        raw_csrf = (request.cookies.get(settings.auth_csrf_cookie_name) or "").strip()
        refresh_val = (request.cookies.get(settings.auth_refresh_cookie_name) or "").strip()
        new_access = create_access_token(
            subject=current_user.id,
            token_version=current_user.token_version,
            session_id=auth_session.id,
            csrf_hash=auth_claims.get("csrf_h"),
            mfa_verified_at=now,
        )
        if refresh_val and raw_csrf:
            set_auth_cookies(
                response,
                access_token=new_access,
                refresh_token=refresh_val,
                csrf_token=raw_csrf,
            )
    record_mfa_audit_log(
        session,
        actor=current_user,
        actor_role=str(current_user.role),
        target=current_user,
        action=f"step_up.{audit_action}",
        before_mfa_enabled=True,
        after_mfa_enabled=True,
        before_token_version=int(current_user.token_version),
        after_token_version=int(current_user.token_version),
        request_id=request.headers.get("X-Request-Id"),
        reason="Step-up MFA verification refreshed",
    )
    await session.commit()
    return {
        "data": {
            "step_up_verified": True,
            "mfa_verified_at": now.isoformat(),
            "step_up_expires_in": settings.mfa_step_up_max_age_seconds,
        }
    }


@router.post("/mfa/recovery-codes/regenerate", response_model=AuthResponse, summary="Regenerate single-use MFA recovery codes")
async def regenerate_recovery_codes(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_step_up_mfa),
) -> AuthResponse:
    await enforce_mfa_rate_limit(request, current_user.id)
    now = datetime.now(timezone.utc)
    before_ver = int(current_user.token_version)
    recovery_codes = await issue_recovery_codes(session, current_user)
    await revoke_all_user_sessions(session, current_user, reason="mfa_recovery_regenerated", now=now)
    record_mfa_audit_log(
        session,
        actor=current_user,
        actor_role=str(current_user.role),
        target=current_user,
        action="mfa.recovery_codes_regenerated",
        before_mfa_enabled=True,
        after_mfa_enabled=True,
        before_token_version=before_ver,
        after_token_version=int(current_user.token_version),
        request_id=request.headers.get("X-Request-Id"),
        reason="Single-use recovery codes rotated",
    )
    _, csrf_token = await issue_auth_session(
        session,
        current_user,
        response,
        request=request,
        mfa_verified_at=now,
        now=now,
    )
    auth_user = await _build_auth_user(session, current_user)
    return AuthResponse(
        data=AuthTokenData(
            token_type="cookie",
            expires_in=settings.jwt_access_token_expire_minutes * 60,
            user=auth_user,
            csrf_token=csrf_token,
            mfa_verified=True,
            recovery_codes=recovery_codes,
        )
    )


@router.post("/mfa/disable", summary="Disable optional MFA for non-staff accounts only")
async def disable_own_mfa(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_step_up_mfa),
) -> dict[str, object]:
    if requires_mandatory_mfa(getattr(current_user, "role", None)):
        raise APIError(
            403,
            "MFA_MANDATORY_FOR_ROLE",
            "Privileged staff accounts cannot disable mandatory MFA.",
        )
    await reset_user_mfa(
        session,
        actor=current_user,
        actor_role=str(current_user.role),
        target=current_user,
        reason="Standard user disabled optional MFA",
        request_id=request.headers.get("X-Request-Id"),
    )
    await session.commit()
    clear_auth_cookies(response)
    return {"data": {"mfa_enabled": False, "sessions_revoked": True}}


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
    auth_user = await _build_auth_user(session, user)
    return AuthResponse(
        data=AuthTokenData(
            token_type="cookie",
            expires_in=settings.jwt_access_token_expire_minutes * 60,
            user=auth_user,
            csrf_token=csrf_token,
        )
    )


@router.get("/me", response_model=AuthUserResponse, summary="Get the authenticated user")
async def read_current_user(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AuthUserResponse:
    return AuthUserResponse(data=await _build_auth_user(session, current_user))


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
        raise HTTPException_for_logout()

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

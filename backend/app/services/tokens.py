"""JWT access token and short-lived MFA challenge token creation and verification."""

from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

import jwt
from jwt.exceptions import InvalidTokenError

from app.core.config import settings


def _get_secret() -> str:
    """Get the configured JWT secret without exposing it."""
    secret = settings.jwt_secret_key
    if secret is None or not secret.get_secret_value().strip():
        raise RuntimeError("JWT_SECRET_KEY is not configured.")
    return secret.get_secret_value()


def create_access_token(
    subject: UUID | str,
    token_version: int,
    expires_delta: timedelta | None = None,
    *,
    session_id: UUID | str | None = None,
    csrf_hash: str | None = None,
    mfa_verified_at: datetime | None = None,
) -> str:
    """Create a short-lived signed access token."""
    if token_version < 0:
        raise ValueError("Token version cannot be negative.")

    now = datetime.now(timezone.utc)
    expires_at = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.jwt_access_token_expire_minutes)
    )

    if expires_at <= now:
        raise ValueError("Token expiry must be in the future.")

    payload: dict[str, Any] = {
        "sub": str(subject),
        "iat": now,
        "exp": expires_at,
        "type": "access",
        "token_version": token_version,
    }
    if session_id is not None:
        payload["sid"] = str(session_id)
    if csrf_hash is not None:
        payload["csrf_h"] = csrf_hash
    if mfa_verified_at is not None:
        payload["mfa"] = True
        payload["mfa_at"] = int(mfa_verified_at.timestamp())

    return jwt.encode(
        payload,
        _get_secret(),
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(
    token: str,
) -> dict[str, Any] | None:
    """Verify an access JWT and return its claims, or None if invalid."""
    try:
        payload = jwt.decode(
            token,
            _get_secret(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "iat", "exp", "type", "token_version"]},
        )

        if payload.get("type") != "access":
            return None
        if not isinstance(payload.get("sub"), str):
            return None
        if not isinstance(payload.get("token_version"), int) or isinstance(payload.get("token_version"), bool):
            return None
        if payload["token_version"] < 0:
            return None
        if "mfa" in payload and not isinstance(payload["mfa"], bool):
            return None
        if "mfa_at" in payload and (
            not isinstance(payload["mfa_at"], int) or isinstance(payload["mfa_at"], bool)
        ):
            return None

        return payload
    except InvalidTokenError:
        return None


def create_mfa_challenge_token(
    subject: UUID | str,
    token_version: int,
    *,
    purpose: Literal["verify", "enroll"],
    expires_delta: timedelta | None = None,
) -> str:
    """Create a short-lived signed challenge token usable ONLY on MFA endpoints."""
    if token_version < 0:
        raise ValueError("Token version cannot be negative.")
    now = datetime.now(timezone.utc)
    expires_at = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(seconds=settings.mfa_challenge_expire_seconds)
    )
    if expires_at <= now:
        raise ValueError("Challenge expiry must be in the future.")

    payload: dict[str, Any] = {
        "sub": str(subject),
        "iat": now,
        "exp": expires_at,
        "type": "mfa_challenge",
        "purpose": purpose,
        "token_version": token_version,
    }
    return jwt.encode(
        payload,
        _get_secret(),
        algorithm=settings.jwt_algorithm,
    )


def decode_mfa_challenge_token(
    token: str,
    *,
    expected_purpose: Literal["verify", "enroll"] | None = None,
) -> dict[str, Any] | None:
    """Verify an MFA challenge JWT; strictly rejects access and refresh tokens."""
    try:
        payload = jwt.decode(
            token,
            _get_secret(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "iat", "exp", "type", "purpose", "token_version"]},
        )
        if payload.get("type") != "mfa_challenge":
            return None
        if payload.get("purpose") not in {"verify", "enroll"}:
            return None
        if expected_purpose is not None and payload.get("purpose") != expected_purpose:
            return None
        if not isinstance(payload.get("sub"), str):
            return None
        if not isinstance(payload.get("token_version"), int) or isinstance(payload.get("token_version"), bool):
            return None
        if payload["token_version"] < 0:
            return None
        return payload
    except InvalidTokenError:
        return None

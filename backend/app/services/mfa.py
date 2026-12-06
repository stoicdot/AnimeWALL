"""Mandatory staff TOTP MFA, encrypted secret storage, single-use recovery codes, and anti-replay."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import logging
import re
import secrets
from typing import Any
from urllib.parse import quote
from uuid import UUID, uuid4

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor import InvalidToken as InvalidTotpToken
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, settings
from app.core.exceptions import APIError
from app.core.logging import get_current_request_id, redact_log_text, sanitize_log_dict, sanitize_request_id
from app.models.audit_log import AdminAuditLog
from app.models.mfa import UserMfaRecoveryCode
from app.models.user import User
from app.services.rbac import PRIVILEGED_ROLES, revoke_all_user_sessions

logger = logging.getLogger("app.security")

_TOTP_DIGITS = 6
_TOTP_PERIOD_SECONDS = 30
_TOTP_ALLOWED_DRIFT_STEPS = 1
_RECOVERY_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_OTP_RE = re.compile(r"^\d{6}$")


def requires_mandatory_mfa(role: str | None) -> bool:
    """Enforce mandatory MFA for Owner, Admin, and future staff RBAC roles (Sub-admin, Support)."""
    return str(role or "") in PRIVILEGED_ROLES


def _resolve_mfa_key_bytes(app_settings: Settings | None = None) -> bytes:
    """Resolve the dedicated Fernet key for encrypting MFA secrets at rest."""
    active = app_settings or settings
    if active.mfa_encryption_key is not None and active.mfa_encryption_key.get_secret_value().strip():
        return active.mfa_encryption_key.get_secret_value().strip().encode("ascii")

    if active.is_production_like:
        raise APIError(
            503,
            "MFA_CONFIGURATION_ERROR",
            "MFA encryption key is not configured for this environment.",
        )

    seed = (
        active.jwt_secret_key.get_secret_value().strip()
        if active.jwt_secret_key is not None
        else "animewall-dev-mfa-fallback"
    )
    digest = hashlib.sha256(f"{seed}:animewall-mfa-at-rest".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _get_fernet(app_settings: Settings | None = None) -> Fernet:
    return Fernet(_resolve_mfa_key_bytes(app_settings))


def encrypt_totp_secret(secret_b32: str, *, app_settings: Settings | None = None) -> str:
    """Encrypt a Base32 TOTP shared secret at rest using Fernet authenticated encryption."""
    fernet = _get_fernet(app_settings)
    return fernet.encrypt(secret_b32.encode("ascii")).decode("ascii")


def decrypt_totp_secret(ciphertext: str, *, app_settings: Settings | None = None) -> str:
    """Decrypt an encrypted TOTP shared secret, failing closed on corruption or wrong key."""
    fernet = _get_fernet(app_settings)
    try:
        return fernet.decrypt(ciphertext.encode("ascii")).decode("ascii")
    except InvalidToken:
        raise APIError(
            500,
            "MFA_SECRET_UNREADABLE",
            "MFA configuration could not be decrypted safely.",
        ) from None


def generate_totp_secret() -> str:
    """Generate a 160-bit RFC 6238 Base32 secret (without padding)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _totp_from_b32(secret_b32: str) -> TOTP:
    padded = secret_b32.upper()
    pad_len = (-len(padded)) % 8
    raw_secret = base64.b32decode(padded + ("=" * pad_len), casefold=False)
    return TOTP(raw_secret, _TOTP_DIGITS, SHA1(), _TOTP_PERIOD_SECONDS)


def generate_totp_code(secret_b32: str, *, now: datetime | None = None) -> str:
    """Generate a 6-digit RFC 6238 TOTP code for a timestamp (used by tests & provisioning checks)."""
    current_time = now or datetime.now(timezone.utc)
    return _totp_from_b32(secret_b32).generate(int(current_time.timestamp())).decode("ascii")


def build_otpauth_uri(user: User | Any, secret_b32: str, *, app_settings: Settings | None = None) -> str:
    """Construct standard otpauth:// provisioning URI without ever logging it."""
    active = app_settings or settings
    issuer = (active.mfa_issuer_name or "AnimeWall").strip() or "AnimeWall"
    label = quote(f"{issuer}:{user.username}")
    return (
        f"otpauth://totp/{label}"
        f"?secret={secret_b32}"
        f"&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={_TOTP_DIGITS}&period={_TOTP_PERIOD_SECONDS}"
    )


def verify_totp_for_user(
    user: User | Any,
    raw_otp: str,
    *,
    encrypted_secret: str | None = None,
    now: datetime | None = None,
    app_settings: Settings | None = None,
) -> tuple[bool, str | None]:
    """Verify a 6-digit TOTP with tight skew tolerance and strict OTP replay rejection."""
    cleaned = str(raw_otp or "").strip()
    if not _OTP_RE.fullmatch(cleaned):
        return False, "INVALID_MFA_CODE"

    secret_cipher = encrypted_secret if encrypted_secret is not None else getattr(user, "mfa_secret_encrypted", None)
    if not secret_cipher:
        return False, "MFA_NOT_ENROLLED"

    secret_b32 = decrypt_totp_secret(secret_cipher, app_settings=app_settings)
    totp = _totp_from_b32(secret_b32)

    current_time = now or datetime.now(timezone.utc)
    base_step = int(current_time.timestamp()) // _TOTP_PERIOD_SECONDS
    last_step = getattr(user, "mfa_last_verified_timestep", None)

    for offset in range(-_TOTP_ALLOWED_DRIFT_STEPS, _TOTP_ALLOWED_DRIFT_STEPS + 1):
        candidate_step = base_step + offset
        if candidate_step < 0:
            continue
        try:
            totp.verify(cleaned.encode("ascii"), candidate_step * _TOTP_PERIOD_SECONDS)
        except InvalidTotpToken:
            continue

        if last_step is not None and candidate_step <= last_step:
            return False, "OTP_REPLAYED"

        user.mfa_last_verified_timestep = candidate_step
        return True, None

    return False, "INVALID_MFA_CODE"


def _normalize_recovery_code(raw_code: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", str(raw_code or "")).upper()


def hash_recovery_code(user_id: UUID, normalized_code: str, *, app_settings: Settings | None = None) -> str:
    """Compute a domain-separated HMAC-SHA256 hash for recovery code verification at rest."""
    key = _resolve_mfa_key_bytes(app_settings)
    msg = f"recovery:{user_id}:{normalized_code}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


async def issue_recovery_codes(
    session: AsyncSession,
    user: User | Any,
    *,
    count: int | None = None,
    app_settings: Settings | None = None,
) -> list[str]:
    """Replace existing recovery codes and return single-use plaintext codes once."""
    active = app_settings or settings
    code_count = count or active.mfa_recovery_code_count

    await session.execute(
        delete(UserMfaRecoveryCode).where(UserMfaRecoveryCode.user_id == user.id)
    )

    plaintext_codes: list[str] = []
    for _ in range(code_count):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(12))
        formatted = f"{raw[:4]}-{raw[4:8]}-{raw[8:12]}"
        plaintext_codes.append(formatted)
        session.add(
            UserMfaRecoveryCode(
                id=uuid4(),
                user_id=user.id,
                code_hash=hash_recovery_code(user.id, raw, app_settings=active),
            )
        )
    return plaintext_codes


async def consume_recovery_code(
    session: AsyncSession,
    user: User | Any,
    raw_code: str,
    *,
    now: datetime | None = None,
    app_settings: Settings | None = None,
) -> bool:
    """Verify and consume one unused recovery code atomically."""
    normalized = _normalize_recovery_code(raw_code)
    if len(normalized) != 12:
        return False

    digest = hash_recovery_code(user.id, normalized, app_settings=app_settings)
    current_time = now or datetime.now(timezone.utc)
    result = await session.execute(
        update(UserMfaRecoveryCode)
        .where(
            UserMfaRecoveryCode.user_id == user.id,
            UserMfaRecoveryCode.code_hash == digest,
            UserMfaRecoveryCode.used_at.is_(None),
        )
        .values(used_at=current_time)
    )
    return int(getattr(result, "rowcount", 0) or 0) == 1


def record_mfa_audit_log(
    session: AsyncSession,
    *,
    actor: User | Any | None,
    actor_role: str,
    target: User | Any,
    action: str,
    before_mfa_enabled: bool,
    after_mfa_enabled: bool,
    before_token_version: int,
    after_token_version: int,
    request_id: str | None = None,
    reason: str | None = None,
) -> AdminAuditLog:
    """Record a secret-free persistent audit log row for an MFA security event."""
    clean_req_id = sanitize_request_id(request_id) or get_current_request_id()
    clean_reason = redact_log_text(reason)[:500] if reason else None
    before_state = sanitize_log_dict(
        {"mfa_enabled": before_mfa_enabled, "token_version": before_token_version, "role": str(target.role)}
    )
    after_state = sanitize_log_dict(
        {"mfa_enabled": after_mfa_enabled, "token_version": after_token_version, "role": str(target.role)}
    )
    entry = AdminAuditLog(
        id=uuid4(),
        actor_user_id=getattr(actor, "id", None),
        actor_role=actor_role,
        target_user_id=target.id,
        action=action,
        request_id=clean_req_id,
        before_state=before_state,
        after_state=after_state,
        reason=clean_reason,
    )
    session.add(entry)
    logger.info(
        "MFA security event recorded.",
        extra={
            "event": action,
            "request_id": clean_req_id,
            "context": {
                "actor_user_id": str(getattr(actor, "id", None)) if actor else None,
                "target_user_id": str(target.id),
                "target_role": str(target.role),
                "mfa_enabled": after_mfa_enabled,
            },
        },
    )
    return entry


async def reset_user_mfa(
    session: AsyncSession,
    *,
    actor: User | Any | None,
    actor_role: str,
    target: User | Any,
    reason: str,
    request_id: str | None = None,
    now: datetime | None = None,
) -> AdminAuditLog:
    """Reset a user's MFA secrets/recovery codes, revoke sessions, and force re-enrollment on staff."""
    current_time = now or datetime.now(timezone.utc)
    before_mfa = bool(getattr(target, "mfa_enabled", False))
    before_ver = int(getattr(target, "token_version", 0))

    target.mfa_enabled = False
    target.mfa_enrolled_at = None
    target.mfa_secret_encrypted = None
    target.mfa_pending_secret_encrypted = None
    target.mfa_last_verified_timestep = None

    await session.execute(
        delete(UserMfaRecoveryCode).where(UserMfaRecoveryCode.user_id == target.id)
    )
    await revoke_all_user_sessions(
        session,
        target,
        reason="mfa_reset",
        now=current_time,
    )
    return record_mfa_audit_log(
        session,
        actor=actor,
        actor_role=actor_role,
        target=target,
        action="mfa.reset",
        before_mfa_enabled=before_mfa,
        after_mfa_enabled=False,
        before_token_version=before_ver,
        after_token_version=int(target.token_version),
        request_id=request_id,
        reason=reason,
    )

"""Milestone 3 regression tests: deterministic Bearer-vs-cookie precedence & frontend MFA wiring."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from types import SimpleNamespace
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
import pytest

from app.core.config import settings
from app.database import get_db
from app.main import app
from app.models.session import UserSession
from app.models.user import User
from app.services.mfa import encrypt_totp_secret, generate_totp_secret
from app.services.security import hash_password
from app.services.sessions import hash_opaque_token
from app.services.tokens import create_access_token


class _InMemoryPrecedenceDB:
    def __init__(self, *users: User):
        self.users: dict[UUID, User] = {u.id: u for u in users}
        self.sessions: dict[UUID, UserSession] = {}

    async def execute(self, stmt):
        params = stmt.compile().params
        for val in params.values():
            uid = val if isinstance(val, UUID) else None
            if uid is None and isinstance(val, str):
                try:
                    uid = UUID(val)
                except ValueError:
                    uid = None
            if uid is not None and uid in self.users:
                return SimpleNamespace(scalar_one_or_none=lambda u=self.users[uid]: u)
        return SimpleNamespace(scalar_one_or_none=lambda: None)

    async def scalar(self, stmt):
        sql = str(stmt)
        params = stmt.compile().params
        if "FROM user_sessions" in sql:
            for val in params.values():
                if isinstance(val, UUID) and val in self.sessions:
                    sess = self.sessions[val]
                    sess.user = self.users.get(sess.user_id)
                    return sess
        return None


def _build_user(*, username: str, role: str = "user", mfa: bool = False) -> User:
    u = User(
        id=uuid4(),
        username=username,
        email=f"{username}@example.com",
        password_hash=hash_password("Precedence-Test-123!"),
        role=role,
        token_version=0,
        is_active=True,
        mfa_enabled=mfa,
        created_at=datetime.now(timezone.utc),
    )
    if mfa:
        u.mfa_secret_encrypted = encrypt_totp_secret(generate_totp_secret())
        u.mfa_enrolled_at = datetime.now(timezone.utc)
    return u


def _build_session(user: User) -> tuple[UserSession, str, str]:
    sid = uuid4()
    raw_csrf = f"csrf-{uuid4().hex}"
    csrf_hash = hash_opaque_token(raw_csrf)
    now = datetime.now(timezone.utc)
    mfa_at = now if user.mfa_enabled else None
    sess = UserSession(
        id=sid,
        user_id=user.id,
        family_id=uuid4(),
        token_hash=hash_opaque_token(f"ref-{uuid4().hex}"),
        csrf_token_hash=csrf_hash,
        token_version=user.token_version,
        expires_at=now + timedelta(days=1),
        mfa_verified_at=mfa_at,
    )
    access = create_access_token(
        subject=user.id,
        token_version=user.token_version,
        session_id=sid,
        csrf_hash=csrf_hash,
        mfa_verified_at=mfa_at,
    )
    return sess, access, raw_csrf


@pytest.mark.asyncio
async def test_bearer_takes_deterministic_precedence_over_ambient_cookie():
    cookie_owner = _build_user(username="cookie_owner", role="owner", mfa=True)
    bearer_user = _build_user(username="bearer_user", role="user", mfa=False)
    unverified_admin = _build_user(username="unverified_admin", role="admin", mfa=False)

    db = _InMemoryPrecedenceDB(cookie_owner, bearer_user, unverified_admin)
    owner_sess, owner_cookie_jwt, _owner_csrf = _build_session(cookie_owner)
    db.sessions[owner_sess.id] = owner_sess

    app.dependency_overrides[get_db] = lambda: db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
            client.cookies.set(settings.auth_access_cookie_name, owner_cookie_jwt)

            # 1. Cookie-only authenticates as cookie_owner
            res_cookie = await client.get("/api/auth/me")
            assert res_cookie.status_code == 200
            assert res_cookie.json()["data"]["username"] == "cookie_owner"

            # 2. Explicit valid Bearer overrides ambient cookie cleanly
            bearer_jwt = create_access_token(subject=bearer_user.id, token_version=bearer_user.token_version)
            res_bearer = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {bearer_jwt}"})
            assert res_bearer.status_code == 200
            assert res_bearer.json()["data"]["username"] == "bearer_user"

            # 3. Revoked/outdated Bearer fails 401 and MUST NOT fall back to valid cookie
            stale_jwt = create_access_token(subject=bearer_user.id, token_version=99)
            res_revoked = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {stale_jwt}"})
            assert res_revoked.status_code == 401

            # 4. Non-Bearer Authorization header MUST NOT fall back to valid cookie
            res_basic = await client.get("/api/auth/me", headers={"Authorization": "Basic dXNlcjpwYXNz"})
            assert res_basic.status_code == 401

            # 5. Staff Bearer lacking MFA fails 403 MFA_REQUIRED even with MFA-verified cookie in jar
            no_mfa_jwt = create_access_token(subject=unverified_admin.id, token_version=unverified_admin.token_version)
            res_no_mfa = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {no_mfa_jwt}"})
            assert res_no_mfa.status_code == 403
            assert res_no_mfa.json()["error"]["code"] == "MFA_REQUIRED"
    finally:
        app.dependency_overrides.clear()


def test_frontend_mfa_assets_and_storage_hygiene():
    root = Path(__file__).resolve().parents[2]
    index_html = (root / "index.html").read_text(encoding="utf-8")
    auth_js = (root / "js" / "auth.js").read_text(encoding="utf-8")
    api_js = (root / "js" / "api.js").read_text(encoding="utf-8")
    app_js = (root / "js" / "app.js").read_text(encoding="utf-8")
    qr_js = (root / "js" / "qr.js").read_text(encoding="utf-8")

    for required_id in (
        "auth-mfa-verify-form",
        "auth-mfa-enroll-form",
        "auth-mfa-recovery-view",
        "auth-mfa-stepup-form",
        "auth-mfa-security-panel",
        "js/qr.js",
    ):
        assert required_id in index_html

    assert "encodeMatrix" in qr_js and "renderSvg" in qr_js
    assert "api.qrserver.com" not in qr_js and "api.qrserver.com" not in app_js

    for fn in ("beginMfaEnrollment", "verifyMfaEnrollment", "verifyMfa", "stepUpMfa", "regenerateRecoveryCodes"):
        assert fn in api_js

    assert "mfaRequired" in auth_js
    assert "withStepUpMfa" in app_js

    # Secrets, recovery codes, or OTPs must never be persisted to browser storage
    forbidden_tokens = ("mfa", "totp", "secret", "otp", "recovery", "challenge", "token")
    for source_text in (app_js, api_js, qr_js):
        keys = re.findall(r"(?:local|session)Storage\.setItem\(([^,]+)", source_text)
        for key_expr in keys:
            lowered = key_expr.lower()
            assert not any(tok in lowered for tok in forbidden_tokens), f"Forbidden storage write: {key_expr}"
    # Only public non-secret USER_KEY may be written in auth.js
    assert auth_js.count("sessionStorage.setItem") == 1
    assert "USER_KEY" in auth_js
    assert "localStorage.setItem" not in auth_js

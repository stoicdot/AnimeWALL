"""Milestone 2 regression tests: mandatory staff TOTP MFA, recovery codes, anti-replay, step-up, and bypass prevention."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from types import SimpleNamespace
from urllib.parse import unquote
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
import pytest

from app.core.config import Settings, settings, validate_mfa_encryption_key_for_env
from app.core.exceptions import APIError
from app.database import get_db
from app.main import app
from app.models.audit_log import AdminAuditLog
from app.models.mfa import UserMfaRecoveryCode
from app.models.session import UserSession
from app.models.user import User
from app.scripts import reset_owner_mfa as reset_cli
from app.services.mfa import (
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_code,
    generate_totp_secret,
    requires_mandatory_mfa,
    verify_totp_for_user,
)
from app.services.rate_limit import RateLimiter, set_rate_limiter
from app.services.security import hash_password
from app.services.sessions import hash_opaque_token
from app.services.tokens import create_access_token, decode_mfa_challenge_token

TEST_PASSWORD = "Milestone2-Mfa-Password-123!"


class _InMemoryMfaDB:
    """In-memory async DB supporting Users, UserSessions, UserMfaRecoveryCodes, and AdminAuditLogs."""

    def __init__(self, *users: User):
        self.users: dict[UUID, User] = {u.id: u for u in users}
        self.sessions: dict[UUID, UserSession] = {}
        self.recovery_codes: dict[UUID, UserMfaRecoveryCode] = {}
        self.audit_logs: list[AdminAuditLog] = []

    async def get(self, model, pk):
        if model is User:
            return self.users.get(UUID(pk) if isinstance(pk, str) else pk)
        return None

    async def scalar(self, stmt):
        sql = str(stmt)
        params = stmt.compile().params
        if "FROM user_sessions" in sql:
            for val in params.values():
                if isinstance(val, UUID) and val in self.sessions:
                    sess = self.sessions[val]
                    sess.user = self.users.get(sess.user_id)
                    return sess
                if isinstance(val, str):
                    for sess in self.sessions.values():
                        if str(sess.id) == val or sess.token_hash == val:
                            sess.user = self.users.get(sess.user_id)
                            return sess
            return None
        if "FROM users" in sql:
            return self._find_single_user(params)
        return None

    async def scalars(self, stmt):
        sql = str(stmt)
        if sql.startswith("SELECT users.id ") and "FROM users" in sql:
            rows = [u.id for u in self.users.values() if u.role == "owner" and bool(u.is_active)]
            return SimpleNamespace(all=lambda: rows)
        rows = list(self.users.values())
        return SimpleNamespace(all=lambda: rows)

    async def execute(self, stmt):
        sql = str(stmt)
        params = stmt.compile().params
        if sql.startswith("DELETE FROM user_mfa_recovery_codes"):
            uid = next((v for v in params.values() if isinstance(v, UUID)), None)
            to_del = [cid for cid, rec in self.recovery_codes.items() if uid is None or rec.user_id == uid]
            for cid in to_del:
                self.recovery_codes.pop(cid, None)
            return SimpleNamespace(rowcount=len(to_del))
        if sql.startswith("UPDATE user_mfa_recovery_codes"):
            uid = next((v for v in params.values() if isinstance(v, UUID)), None)
            digest = params.get("code_hash_1") or next(
                (v for v in params.values() if isinstance(v, str) and len(v) == 64),
                None,
            )
            used_at = params.get("used_at") or datetime.now(timezone.utc)
            updated = 0
            for rec in self.recovery_codes.values():
                if rec.user_id == uid and rec.code_hash == digest and rec.used_at is None:
                    rec.used_at = used_at
                    updated += 1
                    break
            return SimpleNamespace(rowcount=updated)
        if sql.startswith("UPDATE user_sessions"):
            now = datetime.now(timezone.utc)
            revoked_at = params.get("revoked_at", now)
            reason = params.get("revocation_reason", "revoked")
            target_uid = next((v for v in params.values() if isinstance(v, UUID) and v in self.users), None)
            target_families = {
                v for v in params.values() if isinstance(v, UUID) and v not in self.users
            }
            for v in params.values():
                if isinstance(v, (list, tuple, set)):
                    for inner in v:
                        if isinstance(inner, UUID):
                            target_families.add(inner)
            count = 0
            for sess in self.sessions.values():
                if sess.revoked_at is not None:
                    continue
                if target_families and sess.family_id not in target_families:
                    continue
                if target_uid is not None and not target_families and sess.user_id != target_uid:
                    continue
                sess.revoked_at = revoked_at
                sess.revocation_reason = reason
                count += 1
            return SimpleNamespace(rowcount=count)
        if "FROM users" in sql:
            return SimpleNamespace(scalar_one_or_none=lambda: self._find_single_user(params))
        return SimpleNamespace(scalar_one_or_none=lambda: None, rowcount=0)

    def _find_single_user(self, params: dict) -> User | None:
        for val in params.values():
            if isinstance(val, UUID) and val in self.users:
                return self.users[val]
            if isinstance(val, str):
                for user in self.users.values():
                    if str(user.id) == val or user.email == val or user.username == val:
                        return user
        return None

    def add(self, obj):
        if isinstance(obj, UserSession):
            obj.user = self.users.get(obj.user_id)
            self.sessions[obj.id] = obj
        elif isinstance(obj, UserMfaRecoveryCode):
            self.recovery_codes[obj.id] = obj
        elif isinstance(obj, AdminAuditLog):
            if obj.created_at is None:
                obj.created_at = datetime.now(timezone.utc)
            self.audit_logs.append(obj)
        elif isinstance(obj, User):
            if obj.id is None:
                obj.id = uuid4()
            self.users[obj.id] = obj

    async def flush(self):
        return None

    async def commit(self):
        return None

    async def rollback(self):
        return None


def _make_user(*, username: str, role: str = "user", mfa_enabled: bool = False) -> User:
    return User(
        id=uuid4(),
        username=username,
        email=f"{username}@example.com",
        password_hash=hash_password(TEST_PASSWORD),
        role=role,
        token_version=0,
        is_active=True,
        mfa_enabled=mfa_enabled,
        created_at=datetime.now(timezone.utc),
    )


def _attach_enrolled_totp(db: _InMemoryMfaDB, user: User) -> str:
    secret = generate_totp_secret()
    user.mfa_enabled = True
    user.mfa_enrolled_at = datetime.now(timezone.utc)
    user.mfa_secret_encrypted = encrypt_totp_secret(secret)
    return secret


@pytest.fixture(autouse=True)
def _isolated_env():
    set_rate_limiter(RateLimiter(app_settings=settings))
    yield
    app.dependency_overrides.clear()
    set_rate_limiter(RateLimiter(app_settings=settings))


@pytest.mark.asyncio
async def test_staff_enrollment_encrypted_secret_recovery_codes_and_no_secret_logs(caplog):
    caplog.set_level(logging.INFO)
    owner = _make_user(username="founder_mfa", role="owner", mfa_enabled=False)
    db = _InMemoryMfaDB(owner)
    app.dependency_overrides[get_db] = lambda: db

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        # 1. Login for unenrolled owner returns enrollment challenge, NO session cookies
        login_res = await client.post(
            "/api/auth/login",
            json={"email": owner.email, "password": TEST_PASSWORD},
            headers={"Origin": "http://127.0.0.1:8000"},
        )
        assert login_res.status_code == 200
        login_data = login_res.json()["data"]
        assert login_data["token_type"] == "mfa_required"
        assert login_data["mfa_required"] is True
        assert login_data["mfa_status"] == "enrollment_required"
        assert login_data["challenge_token"]
        assert not login_res.cookies.get(settings.auth_access_cookie_name)
        assert not login_res.cookies.get(settings.auth_refresh_cookie_name)

        # 2. Begin enrollment -> encrypted pending secret stored, plaintext returned once
        begin_res = await client.post(
            "/api/auth/mfa/enroll/begin",
            json={"challenge_token": login_data["challenge_token"]},
        )
        assert begin_res.status_code == 200
        begin_data = begin_res.json()["data"]
        secret = begin_data["secret"]
        assert f"otpauth://totp/AnimeWall:{owner.username}" in unquote(begin_data["otpauth_uri"])
        assert owner.mfa_pending_secret_encrypted is not None
        assert secret not in owner.mfa_pending_secret_encrypted
        assert decrypt_totp_secret(owner.mfa_pending_secret_encrypted) == secret
        assert owner.mfa_enabled is False

        # 3. Verify invalid OTP rejected before activation
        bad_otp = await client.post(
            "/api/auth/mfa/enroll/verify",
            json={"challenge_token": login_data["challenge_token"], "otp_code": "000000"},
        )
        assert bad_otp.status_code == 401
        assert owner.mfa_enabled is False

        # 4. Verify live OTP activates MFA, stores only hashed recovery codes, bumps token_version, issues session
        live_otp = generate_totp_code(secret)
        verify_res = await client.post(
            "/api/auth/mfa/enroll/verify",
            json={"challenge_token": login_data["challenge_token"], "otp_code": live_otp},
        )
        assert verify_res.status_code == 200
        verify_data = verify_res.json()["data"]
        assert verify_data["mfa_verified"] is True
        assert verify_data["csrf_token"]
        recovery_codes = verify_data["recovery_codes"]
        assert len(recovery_codes) == settings.mfa_recovery_code_count
        assert owner.mfa_enabled is True
        assert owner.mfa_pending_secret_encrypted is None
        assert owner.token_version == 1
        assert verify_res.cookies.get(settings.auth_access_cookie_name)

        # Verify DB stores only hashes, never plaintext recovery codes
        assert len(db.recovery_codes) == len(recovery_codes)
        stored_hashes = {rec.code_hash for rec in db.recovery_codes.values()}
        for raw_code in recovery_codes:
            assert raw_code not in stored_hashes
            assert len(raw_code.replace("-", "")) == 12

        # Authenticated access now works
        me_res = await client.get("/api/auth/me")
        assert me_res.status_code == 200
        assert me_res.json()["data"]["mfa_enabled"] is True

    # Ensure no logs ever contain OTPs, TOTP secret, otpauth URI, or recovery codes
    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert secret not in joined_logs
    assert live_otp not in joined_logs
    for rc in recovery_codes:
        assert rc not in joined_logs


def test_expired_and_replayed_otp_rejected_and_fernet_prod_enforced():
    owner = _make_user(username="replay_owner", role="owner")
    secret = generate_totp_secret()
    owner.mfa_secret_encrypted = encrypt_totp_secret(secret)
    owner.mfa_enabled = True

    t0 = datetime(2026, 12, 4, 12, 0, 10, tzinfo=timezone.utc)
    code_t0 = generate_totp_code(secret, now=t0)

    # Expired OTP (> 30s * 1 drift step away) rejected cleanly
    ok_expired, reason_exp = verify_totp_for_user(
        owner,
        code_t0,
        now=t0 + timedelta(seconds=120),
    )
    assert ok_expired is False
    assert reason_exp == "INVALID_MFA_CODE"

    # First acceptance succeeds & records timestep
    ok_first, err_first = verify_totp_for_user(owner, code_t0, now=t0)
    assert ok_first is True
    assert err_first is None

    # Exact same OTP replay inside same step (or +/- 1s) rejected!
    ok_replay, reason_replay = verify_totp_for_user(
        owner,
        code_t0,
        now=t0 + timedelta(seconds=5),
    )
    assert ok_replay is False
    assert reason_replay == "OTP_REPLAYED"

    # Next 30s window OTP succeeds
    t1 = t0 + timedelta(seconds=30)
    code_t1 = generate_totp_code(secret, now=t1)
    assert code_t1 != code_t0
    ok_next, err_next = verify_totp_for_user(owner, code_t1, now=t1)
    assert ok_next is True
    assert err_next is None

    # Production requires non-placeholder Fernet MFA_ENCRYPTION_KEY
    with pytest.raises(ValueError, match="MFA_ENCRYPTION_KEY"):
        validate_mfa_encryption_key_for_env(None, app_env="production")

    valid_fernet = Fernet.generate_key().decode("ascii")
    prod_cfg = Settings(
        database_url="postgresql+asyncpg://u:p@127.0.0.1:5432/db",
        app_env="production",
        debug=False,
        jwt_secret_key="prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
        mfa_encryption_key=valid_fernet,
        supabase_url="https://prodproj.supabase.co",
        supabase_service_role_key="sb-secret-prod-service-role-key-1234567890",
        cors_origins=["https://animewall.example"],
        rate_limit_enabled=True,
        rate_limit_backend="redis",
        rate_limit_redis_url="rediss://:redis-pass@redis.internal:6379/0",
        https_enabled=True,
    )
    ct = encrypt_totp_secret(secret, app_settings=prod_cfg)
    assert decrypt_totp_secret(ct, app_settings=prod_cfg) == secret

    # Corrupt ciphertext fails closed
    with pytest.raises(APIError) as bad_dec:
        decrypt_totp_secret("not-valid-fernet-token", app_settings=prod_cfg)
    assert bad_dec.value.code == "MFA_SECRET_UNREADABLE"


@pytest.mark.asyncio
async def test_recovery_code_single_use_regeneration_and_mfa_rate_limiting():
    admin = _make_user(username="staff_admin", role="admin")
    db = _InMemoryMfaDB(admin)
    secret = _attach_enrolled_totp(db, admin)
    app.dependency_overrides[get_db] = lambda: db

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        # Enroll fresh recovery codes via active MFA session
        res_login = await client.post(
            "/api/auth/login",
            json={"email": admin.email, "password": TEST_PASSWORD},
        )
        challenge1 = res_login.json()["data"]["challenge_token"]
        otp1 = generate_totp_code(secret)
        ver1 = await client.post(
            "/api/auth/mfa/verify",
            json={"challenge_token": challenge1, "otp_code": otp1},
        )
        assert ver1.status_code == 200
        csrf1 = ver1.json()["data"]["csrf_token"]

        regen = await client.post(
            "/api/auth/mfa/recovery-codes/regenerate",
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": csrf1},
        )
        assert regen.status_code == 200
        codes = regen.json()["data"]["recovery_codes"]
        assert len(codes) == settings.mfa_recovery_code_count

        # Log out, sign in again, use recovery code #0 ONCE cleanly
        csrf2 = regen.json()["data"]["csrf_token"]
        await client.post(
            "/api/auth/logout",
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": csrf2},
        )

        res_login2 = await client.post(
            "/api/auth/login",
            json={"email": admin.email, "password": TEST_PASSWORD},
        )
        challenge2 = res_login2.json()["data"]["challenge_token"]
        rec_ok = await client.post(
            "/api/auth/mfa/verify",
            json={"challenge_token": challenge2, "recovery_code": codes[0]},
        )
        assert rec_ok.status_code == 200

        # Reusing the same consumed recovery code #0 MUST fail
        res_login3 = await client.post(
            "/api/auth/login",
            json={"email": admin.email, "password": TEST_PASSWORD},
        )
        challenge3 = res_login3.json()["data"]["challenge_token"]
        rec_replay = await client.post(
            "/api/auth/mfa/verify",
            json={"challenge_token": challenge3, "recovery_code": codes[0].lower().replace("-", "")},
        )
        assert rec_replay.status_code == 401
        assert rec_replay.json()["error"]["code"] == "INVALID_RECOVERY_CODE"

        # Repeated invalid MFA attempts trigger Redis-compatible rate limiter lockout (limit=5 per user)
        statuses = []
        for _ in range(5):
            r = await client.post(
                "/api/auth/mfa/verify",
                json={"challenge_token": challenge3, "otp_code": "111111"},
            )
            statuses.append(r.status_code)
        assert 429 in statuses


@pytest.mark.asyncio
async def test_mfa_bypass_blocked_across_bearer_cookie_refresh_and_mandatory_roles():
    assert requires_mandatory_mfa("owner") is True
    assert requires_mandatory_mfa("admin") is True
    assert requires_mandatory_mfa("sub_admin") is True
    assert requires_mandatory_mfa("support") is True
    assert requires_mandatory_mfa("user") is False

    owner = _make_user(username="op_owner", role="owner", mfa_enabled=False)
    admin = _make_user(username="op_admin", role="admin", mfa_enabled=True)
    sub_admin = _make_user(username="op_sub", role="sub_admin", mfa_enabled=False)
    support = _make_user(username="op_sup", role="support", mfa_enabled=False)
    db = _InMemoryMfaDB(owner, admin, sub_admin, support)
    _attach_enrolled_totp(db, admin)
    app.dependency_overrides[get_db] = lambda: db

    # Legacy/forged non-MFA access JWT for any privileged role MUST be rejected (403 MFA_REQUIRED)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        for staff in (owner, admin, sub_admin, support):
            non_mfa_jwt = create_access_token(subject=staff.id, token_version=staff.token_version)
            me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {non_mfa_jwt}"})
            assert me.status_code == 403
            assert me.json()["error"]["code"] == "MFA_REQUIRED"

        # Challenge token CANNOT be used as Bearer token on /api/auth/me or /api/admin/users
        login_admin = await client.post(
            "/api/auth/login",
            json={"email": admin.email, "password": TEST_PASSWORD},
        )
        ch = login_admin.json()["data"]["challenge_token"]
        assert decode_mfa_challenge_token(ch) is not None
        assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {ch}"})).status_code == 401
        assert (await client.get("/api/admin/users", headers={"Authorization": f"Bearer {ch}"})).status_code == 401

        # Refresh session lacking mfa_verified_at for staff MUST revoke & reject (401)
        sid = uuid4()
        raw_ref = f"ref-{uuid4().hex}"
        raw_csrf = f"csrf-{uuid4().hex}"
        db.add(
            UserSession(
                id=sid,
                user_id=admin.id,
                family_id=uuid4(),
                token_hash=hash_opaque_token(raw_ref),
                csrf_token_hash=hash_opaque_token(raw_csrf),
                token_version=admin.token_version,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                mfa_verified_at=None,
            )
        )
        client.cookies.update({
            settings.auth_refresh_cookie_name: raw_ref,
            settings.auth_csrf_cookie_name: raw_csrf,
        })
        bypass_refresh = await client.post(
            "/api/auth/refresh",
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": raw_csrf},
        )
        assert bypass_refresh.status_code == 401
        assert db.sessions[sid].revoked_at is not None


@pytest.mark.asyncio
async def test_step_up_mfa_enforced_and_owner_reset_revokes_staff_sessions():
    owner = _make_user(username="op_owner", role="owner")
    admin = _make_user(username="op_admin", role="admin")
    target_user = _make_user(username="plain_user", role="user")
    db = _InMemoryMfaDB(owner, admin, target_user)
    owner_secret = _attach_enrolled_totp(db, owner)
    _attach_enrolled_totp(db, admin)
    app.dependency_overrides[get_db] = lambda: db

    # Issue Owner cookie session with STALE mfa_verified_at (> 600s old)
    stale_time = datetime.now(timezone.utc) - timedelta(seconds=settings.mfa_step_up_max_age_seconds + 60)
    sid = uuid4()
    raw_ref = f"ref-{uuid4().hex}"
    raw_csrf = f"csrf-{uuid4().hex}"
    csrf_hash = hash_opaque_token(raw_csrf)
    db.add(
        UserSession(
            id=sid,
            user_id=owner.id,
            family_id=uuid4(),
            token_hash=hash_opaque_token(raw_ref),
            csrf_token_hash=csrf_hash,
            token_version=owner.token_version,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            mfa_verified_at=stale_time,
        )
    )
    stale_access = create_access_token(
        subject=owner.id,
        token_version=owner.token_version,
        session_id=sid,
        csrf_hash=csrf_hash,
        mfa_verified_at=stale_time,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        client.cookies.update({
            settings.auth_access_cookie_name: stale_access,
            settings.auth_refresh_cookie_name: raw_ref,
            settings.auth_csrf_cookie_name: raw_csrf,
        })
        # Normal read still succeeds
        assert (await client.get("/api/admin/users")).status_code == 200

        # Sensitive role change & disable & reset blocked by STEP_UP_MFA_REQUIRED
        stale_patch = await client.patch(
            f"/api/admin/users/{target_user.id}",
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": raw_csrf},
            json={"role": "sub_admin"},
        )
        assert stale_patch.status_code == 403
        assert stale_patch.json()["error"]["code"] == "STEP_UP_MFA_REQUIRED"

        # Step up with fresh TOTP code
        fresh_otp = generate_totp_code(owner_secret)
        step_up_res = await client.post(
            "/api/auth/mfa/step-up",
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": raw_csrf},
            json={"otp_code": fresh_otp},
        )
        assert step_up_res.status_code == 200
        assert step_up_res.json()["data"]["step_up_verified"] is True

        # Privileged owner CANNOT disable own mandatory MFA
        disable_attempt = await client.post(
            "/api/auth/mfa/disable",
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": raw_csrf},
        )
        assert disable_attempt.status_code == 403
        assert disable_attempt.json()["error"]["code"] == "MFA_MANDATORY_FOR_ROLE"

        # Sensitive role change NOW succeeds with fresh step-up
        ok_patch = await client.patch(
            f"/api/admin/users/{target_user.id}",
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": raw_csrf},
            json={"role": "sub_admin", "reason": "Verified reviewer"},
        )
        assert ok_patch.status_code == 200

        # Owner resets Admin's MFA -> revokes Admin sessions, clears secret, forces re-enrollment
        old_admin_token = create_access_token(
            subject=admin.id,
            token_version=admin.token_version,
            mfa_verified_at=datetime.now(timezone.utc),
        )
        reset_res = await client.post(
            f"/api/admin/users/{admin.id}/mfa/reset",
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": raw_csrf},
            json={"reason": "Lost phone device"},
        )
        assert reset_res.status_code == 200
        assert admin.mfa_enabled is False
        assert admin.mfa_secret_encrypted is None
        assert admin.token_version == 1

        # Old admin token rejected immediately (clear owner cookies first)
        client.cookies.clear()
        assert (
            await client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_admin_token}"})
        ).status_code == 401

        # CLI reset validation rejects missing confirm / invalid UUID
        assert reset_cli.main(["--user-id", str(owner.id), "--reason", "test"]) == 2
        assert reset_cli.main(["--user-id", "not-a-uuid", "--confirm", "--reason", "test"]) == 2

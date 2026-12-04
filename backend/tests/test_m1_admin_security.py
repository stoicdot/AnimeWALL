"""Milestone 1 regression tests: Owner protection, RBAC escalation prevention, session revocation, and audit logs."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
import pytest

from app.core.config import settings
from app.core.exceptions import APIError
from app.database import get_db
from app.main import app
from app.models.audit_log import AdminAuditLog
from app.models.session import UserSession
from app.models.user import User
from app.scripts import bootstrap_owner as bootstrap_cli
from app.services.rate_limit import reset_rate_limiter_state
from app.services.rbac import (
    apply_user_security_change,
    assert_can_delete_user,
    bootstrap_owner_account,
)
from app.services.security import hash_password
from app.services.sessions import hash_opaque_token
from app.services.tokens import create_access_token

TEST_PASSWORD = "Milestone1-Secure-Password-123!"


class _MultiUserSecurityDB:
    """In-memory async DB harness supporting Users, UserSessions, and AdminAuditLogs."""

    def __init__(self, *users: User):
        self.users: dict[UUID, User] = {u.id: u for u in users}
        self.sessions: dict[UUID, UserSession] = {}
        self.audit_logs: list[AdminAuditLog] = []
        self.commits = 0

    async def get(self, model, pk):
        if model is User:
            if isinstance(pk, str):
                pk = UUID(pk)
            return self.users.get(pk)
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
        if "SELECT users.id" in sql and "role =" in sql:
            rows = [
                u.id
                for u in self.users.values()
                if u.role == "owner" and bool(u.is_active)
            ]
            return SimpleNamespace(all=lambda: rows)
        rows = list(self.users.values())
        return SimpleNamespace(all=lambda: rows)

    async def execute(self, stmt):
        sql = str(stmt)
        params = stmt.compile().params
        if sql.startswith("UPDATE user_sessions"):
            now = datetime.now(timezone.utc)
            revoked_at = params.get("revoked_at", now)
            reason = params.get("revocation_reason", "revoked")
            target_uid = params.get("user_id_1")
            if target_uid is None:
                for val in params.values():
                    if isinstance(val, UUID) and val in self.users:
                        target_uid = val
                        break
            for sess in self.sessions.values():
                if sess.revoked_at is None and (target_uid is None or sess.user_id == target_uid):
                    sess.revoked_at = revoked_at
                    sess.revocation_reason = reason
            return SimpleNamespace(rowcount=1)
        if "FROM users" in sql:
            found = self._find_single_user(params)
            return SimpleNamespace(scalar_one_or_none=lambda: found)
        return SimpleNamespace(scalar_one_or_none=lambda: None)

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
        self.commits += 1
        return None

    async def rollback(self):
        return None


def _make_user(*, username: str, role: str = "user", is_active: bool = True, mfa_enabled: bool | None = None) -> User:
    resolved_mfa = (role != "user") if mfa_enabled is None else mfa_enabled
    return User(
        id=uuid4(),
        username=username,
        email=f"{username}@example.com",
        password_hash=hash_password(TEST_PASSWORD),
        role=role,
        token_version=0,
        is_active=is_active,
        mfa_enabled=resolved_mfa,
        created_at=datetime.now(timezone.utc),
    )


def _bearer_headers(user: User, *, request_id: str | None = None, mfa_verified_at: datetime | None = None) -> dict[str, str]:
    resolved_mfa_at = mfa_verified_at or (datetime.now(timezone.utc) if getattr(user, "mfa_enabled", False) else None)
    token = create_access_token(
        subject=user.id,
        token_version=user.token_version,
        mfa_verified_at=resolved_mfa_at,
    )
    headers = {"Authorization": f"Bearer {token}"}
    if request_id:
        headers["X-Request-Id"] = request_id
    return headers


def _seed_cookie_session(db: _MultiUserSecurityDB, user: User) -> tuple[dict[str, str], dict[str, str]]:
    sid = uuid4()
    raw_refresh = f"refresh-{uuid4().hex}"
    raw_csrf = f"csrf-{uuid4().hex}"
    csrf_hash = hash_opaque_token(raw_csrf)
    mfa_ts = datetime.now(timezone.utc) if getattr(user, "mfa_enabled", False) else None
    db.add(
        UserSession(
            id=sid,
            user_id=user.id,
            family_id=uuid4(),
            token_hash=hash_opaque_token(raw_refresh),
            csrf_token_hash=csrf_hash,
            token_version=user.token_version,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
            mfa_verified_at=mfa_ts,
        )
    )
    access_jwt = create_access_token(
        subject=user.id,
        token_version=user.token_version,
        session_id=sid,
        csrf_hash=csrf_hash,
        mfa_verified_at=mfa_ts,
    )
    cookies = {
        settings.auth_access_cookie_name: access_jwt,
        settings.auth_refresh_cookie_name: raw_refresh,
        settings.auth_csrf_cookie_name: raw_csrf,
    }
    headers = {
        "X-CSRF-Token": raw_csrf,
        "Origin": "http://test",
    }
    return cookies, headers


@pytest.fixture(autouse=True)
def _clean_overrides_and_limits():
    reset_rate_limiter_state()
    yield
    app.dependency_overrides.clear()
    reset_rate_limiter_state()


@pytest.mark.asyncio
async def test_owner_can_assign_permitted_roles_records_audit_log_and_revokes_sessions():
    owner = _make_user(username="founder_op", role="owner")
    target = _make_user(username="helper_one", role="user")
    db = _MultiUserSecurityDB(owner, target)
    cookies, csrf_headers = _seed_cookie_session(db, target)
    old_target_bearer = _bearer_headers(target)

    app.dependency_overrides[get_db] = lambda: db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Promote user -> support, then sub_admin, then admin, with sanitized audit reason
        for expected_role in ("support", "sub_admin", "admin"):
            req_id = f"req-{expected_role}-001"
            res = await client.patch(
                f"/api/admin/users/{target.id}",
                headers=_bearer_headers(owner, request_id=req_id),
                json={
                    "role": expected_role,
                    "reason": "Promote reviewer; Bearer eyJhbGciOiJIUzI1NiJ9.abcdef.123 password=leaked",
                },
            )
            assert res.status_code == 200
            body = res.json()["data"]
            assert body["role"] == expected_role
            assert body["sessions_invalidated"] is True
            assert body["audit_log_id"] is not None

        # Existing Bearer token AND HttpOnly cookie session + refresh are immediately rejected
        me_old_bearer = await client.get("/api/auth/me", headers=old_target_bearer)
        assert me_old_bearer.status_code == 401

        client.cookies.update(cookies)
        me_old_cookie = await client.get("/api/auth/me")
        assert me_old_cookie.status_code == 401

        refresh_old = await client.post("/api/auth/refresh", headers=csrf_headers)
        assert refresh_old.status_code == 401

    assert target.token_version == 3
    assert all(s.revoked_at is not None for s in db.sessions.values())
    assert len(db.audit_logs) == 3

    first_log = db.audit_logs[0]
    assert first_log.actor_user_id == owner.id
    assert first_log.actor_role == "owner"
    assert first_log.target_user_id == target.id
    assert first_log.action == "user.role_changed"
    assert first_log.request_id == "req-support-001"
    assert first_log.before_state == {"role": "user", "is_active": True, "token_version": 0}
    assert first_log.after_state == {"role": "support", "is_active": True, "token_version": 1}
    assert "eyJhbGciOiJIUzI1NiJ9" not in (first_log.reason or "")
    assert "Bearer ***" in (first_log.reason or "")
    assert "leaked" not in (first_log.reason or "")


@pytest.mark.asyncio
async def test_admin_cannot_assign_privileged_roles_or_modify_owner_but_can_toggle_standard_user():
    owner = _make_user(username="founder_op", role="owner")
    admin = _make_user(username="moderator_one", role="admin")
    standard_user = _make_user(username="reader_one", role="user")
    sub_admin = _make_user(username="sub_one", role="sub_admin")
    db = _MultiUserSecurityDB(owner, admin, standard_user, sub_admin)

    app.dependency_overrides[get_db] = lambda: db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for role_attempt in ("support", "sub_admin", "admin", "owner"):
            res = await client.patch(
                f"/api/admin/users/{standard_user.id}",
                headers=_bearer_headers(admin),
                json={"role": role_attempt},
            )
            assert res.status_code == 403
            assert res.json()["error"]["code"] == "OWNER_REQUIRED"

        # Admin cannot modify Owner or any privileged account
        res_owner = await client.patch(
            f"/api/admin/users/{owner.id}",
            headers=_bearer_headers(admin),
            json={"is_active": False},
        )
        assert res_owner.status_code == 403
        assert res_owner.json()["error"]["code"] == "OWNER_REQUIRED"

        res_sub = await client.patch(
            f"/api/admin/users/{sub_admin.id}",
            headers=_bearer_headers(admin),
            json={"is_active": False},
        )
        assert res_sub.status_code == 403
        assert res_sub.json()["error"]["code"] == "OWNER_REQUIRED"

        # Admin CAN deactivate standard 'user', revoking sessions & creating audit log
        res_deact = await client.patch(
            f"/api/admin/users/{standard_user.id}",
            headers=_bearer_headers(admin, request_id="req-deact-user"),
            json={"is_active": False},
        )
        assert res_deact.status_code == 200
        assert standard_user.is_active is False
        assert standard_user.token_version == 1
        deact_logs = [log for log in db.audit_logs if log.action == "user.deactivated"]
        denied_logs = [log for log in db.audit_logs if log.action == "rbac.access_denied"]
        assert len(deact_logs) == 1
        assert len(denied_logs) == 6


@pytest.mark.asyncio
async def test_unauthorized_requests_sub_admin_support_and_self_promotion_rejected():
    owner = _make_user(username="founder_op", role="owner")
    admin = _make_user(username="moderator_one", role="admin")
    sub_admin = _make_user(username="sub_one", role="sub_admin")
    support = _make_user(username="support_one", role="support")
    user = _make_user(username="regular_one", role="user")
    db = _MultiUserSecurityDB(owner, admin, sub_admin, support, user)

    app.dependency_overrides[get_db] = lambda: db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Unauthenticated -> 401
        assert (await client.get("/api/admin/users")).status_code == 401
        assert (
            await client.patch(f"/api/admin/users/{user.id}", json={"role": "admin"})
        ).status_code == 401

        # user and ungranted sub_admin cannot list users (403); support has scoped read-only users:read (200)
        for no_list_actor in (user, sub_admin):
            assert (
                await client.get("/api/admin/users", headers=_bearer_headers(no_list_actor))
            ).status_code == 403
        assert (
            await client.get("/api/admin/users", headers=_bearer_headers(support))
        ).status_code == 200

        # user, support, and sub_admin cannot modify or manage roles -> 403
        for low_priv in (user, support, sub_admin):
            assert (
                await client.patch(
                    f"/api/admin/users/{low_priv.id}",
                    headers=_bearer_headers(low_priv),
                    json={"role": "owner"},
                )
            ).status_code == 403
            assert (
                await client.patch(
                    f"/api/admin/users/{user.id}",
                    headers=_bearer_headers(low_priv),
                    json={"role": "admin"},
                )
            ).status_code == 403

        # Admin self-promotion to owner rejected cleanly
        admin_self = await client.patch(
            f"/api/admin/users/{admin.id}",
            headers=_bearer_headers(admin),
            json={"role": "owner"},
        )
        assert admin_self.status_code == 403

        # Service-level defense-in-depth rejects sub_admin & support even without dependency check
        with pytest.raises(APIError) as exc_sub:
            await apply_user_security_change(
                db, actor=sub_admin, target=user, updates={"role": "admin"}
            )
        assert exc_sub.value.status_code == 403

        with pytest.raises(APIError) as exc_sup:
            await apply_user_security_change(
                db, actor=support, target=user, updates={"is_active": False}
            )
        assert exc_sup.value.status_code == 403

    assert [log for log in db.audit_logs if log.action != "rbac.access_denied"] == []
    assert len(db.audit_logs) == 11


@pytest.mark.asyncio
async def test_last_active_owner_cannot_be_demoted_deactivated_or_deleted():
    owner1 = _make_user(username="founder_one", role="owner")
    owner2 = _make_user(username="founder_two", role="owner")
    db = _MultiUserSecurityDB(owner1)

    app.dependency_overrides[get_db] = lambda: db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Owner cannot self-demote or self-deactivate via HTTP
        self_demote = await client.patch(
            f"/api/admin/users/{owner1.id}",
            headers=_bearer_headers(owner1),
            json={"role": "admin"},
        )
        assert self_demote.status_code == 409

        self_deact = await client.patch(
            f"/api/admin/users/{owner1.id}",
            headers=_bearer_headers(owner1),
            json={"is_active": False},
        )
        assert self_deact.status_code == 409

        # Even if another owner actor existed on a single-active-owner check, last active owner is protected
        with pytest.raises(APIError) as exc_del:
            await assert_can_delete_user(db, actor=owner2, target=owner1)
        assert exc_del.value.code == "LAST_OWNER_PROTECTED"

        with pytest.raises(APIError) as exc_demote:
            await apply_user_security_change(
                db, actor=owner2, target=owner1, updates={"role": "admin"}
            )
        assert exc_demote.value.code == "LAST_OWNER_PROTECTED"

        # With a second active owner added, owner1 MAY demote owner2, leaving owner1 protected
        db.add(owner2)
        res_demote_second = await client.patch(
            f"/api/admin/users/{owner2.id}",
            headers=_bearer_headers(owner1),
            json={"role": "admin"},
        )
        assert res_demote_second.status_code == 200
        assert owner2.role == "admin"

    assert owner1.role == "owner"
    assert owner1.is_active is True


@pytest.mark.asyncio
async def test_owner_bootstrap_requires_explicit_uuid_and_never_matches_username_or_email():
    admin_founder = _make_user(username="stoicdot", role="admin")
    normal_user = _make_user(username="owner", role="user")
    db = _MultiUserSecurityDB(admin_founder, normal_user)

    # Normal user named "owner" cannot be bootstrapped
    with pytest.raises(APIError) as exc_user:
        await bootstrap_owner_account(db, user_id=normal_user.id, reason="invalid")
    assert exc_user.value.code == "ADMIN_ACCOUNT_REQUIRED"

    # CLI rejects missing --confirm or non-UUID username/email strings
    assert bootstrap_cli.main(["--user-id", str(admin_founder.id)]) == 2
    assert bootstrap_cli.main(["--user-id", "stoicdot", "--confirm"]) == 2

    # Valid explicit UUID bootstrap succeeds, bumps token_version, revokes sessions, logs audit
    _seed_cookie_session(db, admin_founder)
    promoted, audit = await bootstrap_owner_account(
        db,
        user_id=admin_founder.id,
        reason="Founder UUID verified bootstrap",
    )
    assert promoted.role == "owner"
    assert promoted.token_version == 1
    assert all(s.revoked_at is not None for s in db.sessions.values())
    assert audit is not None and audit.action == "owner.bootstrapped"

    # Second call when another admin tries to bootstrap fails closed
    other_admin = _make_user(username="admin_two", role="admin")
    db.add(other_admin)
    with pytest.raises(APIError) as exc_dup:
        await bootstrap_owner_account(db, user_id=other_admin.id, reason="second")
    assert exc_dup.value.code == "OWNER_ALREADY_EXISTS"

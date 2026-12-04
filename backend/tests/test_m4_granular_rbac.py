"""Milestone 4 regression tests: granular five-role RBAC, allow/deny overrides, delegation, audit logs, and nav groundwork."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
import pytest

from app.core.config import settings
from app.database import get_db
from app.main import app
from app.models.audit_log import AdminAuditLog
from app.models.rbac import UserPermissionOverride
from app.models.session import UserSession
from app.models.user import User
from app.services.mfa import encrypt_totp_secret, generate_totp_secret
from app.services.permissions import (
    ALL_PERMISSIONS,
    OWNER_ONLY_PERMISSIONS,
    SUB_ADMIN_GRANTABLE_PERMISSIONS,
    SUPPORT_PERMISSIONS,
    resolve_effective_permissions,
)
from app.services.rbac import apply_user_security_change
from app.services.security import hash_password
from app.services.sessions import hash_opaque_token
from app.services.tokens import create_access_token

TEST_PASSWORD = "Milestone4-Rbac-Password-123!"


class _InMemoryRbacDB:
    """In-memory async DB harness supporting Users, UserSessions, UserPermissionOverrides, and AdminAuditLogs."""

    def __init__(self, *users: User):
        self.users: dict[UUID, User] = {u.id: u for u in users}
        self.sessions: dict[UUID, UserSession] = {}
        self.overrides: dict[tuple[UUID, str], UserPermissionOverride] = {}
        self.audit_logs: list[AdminAuditLog] = []

    async def get(self, model, pk):
        if model is User:
            uid = UUID(pk) if isinstance(pk, str) else pk
            return self.users.get(uid)
        return None

    async def scalar(self, stmt):
        sql = str(stmt)
        params = stmt.compile().params
        if "count(" in sql.lower() and "FROM users" in sql:
            return len(self.users)
        if "count(" in sql.lower() and "FROM admin_audit_logs" in sql:
            action = params.get("action_1")
            if action:
                return sum(1 for row in self.audit_logs if row.action == action)
            return len(self.audit_logs)
        if "count(" in sql.lower() and "FROM wallpapers" in sql:
            return 0
        if "count(" in sql.lower():
            return 0
        if "FROM user_sessions" in sql:
            for val in params.values():
                if isinstance(val, UUID) and val in self.sessions:
                    sess = self.sessions[val]
                    sess.user = self.users.get(sess.user_id)
                    return sess
        if "FROM users" in sql:
            return self._find_single_user(params)
        return None

    async def scalars(self, stmt):
        sql = str(stmt)
        params = stmt.compile().params
        if "FROM user_permission_overrides" in sql:
            uid = next((v for v in params.values() if isinstance(v, UUID)), None)
            rows = [ov for (u, _), ov in self.overrides.items() if uid is None or u == uid]
            return SimpleNamespace(all=lambda: sorted(rows, key=lambda r: r.permission))
        if "FROM admin_audit_logs" in sql:
            action = params.get("action_1")
            rows = list(reversed(self.audit_logs))
            if action:
                rows = [r for r in rows if r.action == action]
            return SimpleNamespace(all=lambda: rows)
        if sql.startswith("SELECT users.id ") and "FROM users" in sql:
            rows = [u.id for u in self.users.values() if u.role == "owner" and bool(u.is_active)]
            return SimpleNamespace(all=lambda: rows)
        if "FROM wallpapers" in sql:
            return SimpleNamespace(all=lambda: [])
        return SimpleNamespace(all=lambda: list(self.users.values()))

    async def execute(self, stmt):
        sql = str(stmt)
        params = stmt.compile().params
        if sql.startswith("DELETE FROM user_permission_overrides"):
            uid = next((v for v in params.values() if isinstance(v, UUID)), None)
            keys = [k for k in self.overrides if uid is None or k[0] == uid]
            for k in keys:
                self.overrides.pop(k, None)
            return SimpleNamespace(rowcount=len(keys))
        if sql.startswith("UPDATE user_sessions"):
            now = datetime.now(timezone.utc)
            revoked_at = params.get("revoked_at", now)
            reason = params.get("revocation_reason", "revoked")
            target_uid = next((v for v in params.values() if isinstance(v, UUID) and v in self.users), None)
            for sess in self.sessions.values():
                if sess.revoked_at is None and (target_uid is None or sess.user_id == target_uid):
                    sess.revoked_at = revoked_at
                    sess.revocation_reason = reason
            return SimpleNamespace(rowcount=1)
        if "FROM users" in sql:
            found = self._find_single_user(params)
            return SimpleNamespace(scalar_one_or_none=lambda: found)
        return SimpleNamespace(scalar_one_or_none=lambda: None, rowcount=0)

    def _find_single_user(self, params: dict) -> User | None:
        for val in params.values():
            if isinstance(val, UUID) and val in self.users:
                return self.users[val]
            if isinstance(val, str):
                for u in self.users.values():
                    if str(u.id) == val or u.email == val or u.username == val:
                        return u
        return None

    def add(self, obj):
        if isinstance(obj, UserPermissionOverride):
            self.overrides[(obj.user_id, obj.permission)] = obj
        elif isinstance(obj, AdminAuditLog):
            if obj.created_at is None:
                obj.created_at = datetime.now(timezone.utc)
            self.audit_logs.append(obj)
        elif isinstance(obj, UserSession):
            obj.user = self.users.get(obj.user_id)
            self.sessions[obj.id] = obj
        elif isinstance(obj, User):
            self.users[obj.id] = obj

    async def flush(self):
        return None

    async def commit(self):
        return None

    async def rollback(self):
        return None


def _make_staff_user(*, username: str, role: str, mfa: bool = True, active: bool = True) -> User:
    u = User(
        id=uuid4(),
        username=username,
        email=f"{username}@example.com",
        password_hash=hash_password(TEST_PASSWORD),
        role=role,
        is_active=active,
        token_version=0,
        mfa_enabled=mfa if role != "user" else False,
        created_at=datetime.now(timezone.utc),
    )
    if u.mfa_enabled:
        u.mfa_secret_encrypted = encrypt_totp_secret(generate_totp_secret())
        u.mfa_enrolled_at = datetime.now(timezone.utc)
    return u


def _staff_token(user: User, *, mfa_verified: bool = True) -> str:
    return create_access_token(
        subject=user.id,
        token_version=user.token_version,
        mfa_verified_at=datetime.now(timezone.utc) if mfa_verified else None,
    )


def test_permission_registry_allow_deny_resolution():
    # Owner always has full registry; Admin lacks Owner-only governance; Support is scoped read-only
    assert OWNER_ONLY_PERMISSIONS == frozenset(
        {"users:roles.manage", "sub_admins:permissions.manage", "mfa:reset"}
    )
    owner_perms = resolve_effective_permissions("owner")
    assert owner_perms == ALL_PERMISSIONS

    admin_perms = resolve_effective_permissions("admin")
    assert admin_perms == (ALL_PERMISSIONS - OWNER_ONLY_PERMISSIONS)
    for gov in OWNER_ONLY_PERMISSIONS:
        assert gov not in admin_perms

    support_perms = resolve_effective_permissions("support")
    assert support_perms == SUPPORT_PERMISSIONS
    assert "submissions:moderate" not in support_perms
    assert "wallpapers:delete" not in support_perms
    assert "users:status.manage" not in support_perms

    # Sub-admin has zero permissions unless granted; explicit deny always overrides allow; owner-only cannot be granted
    assert resolve_effective_permissions("sub_admin") == frozenset()
    overrides = [
        SimpleNamespace(permission="submissions:read", effect="allow"),
        SimpleNamespace(permission="submissions:moderate", effect="allow"),
        SimpleNamespace(permission="wallpapers:delete", effect="allow"),
        SimpleNamespace(permission="wallpapers:delete", effect="deny"),
        SimpleNamespace(permission="users:roles.manage", effect="allow"),
    ]
    sub_perms = resolve_effective_permissions("sub_admin", overrides)
    assert sub_perms == frozenset({"submissions:read", "submissions:moderate"})
    assert "wallpapers:delete" not in sub_perms
    assert "users:roles.manage" not in sub_perms

    # Normal user overrides cannot elevate privileges
    user_perms = resolve_effective_permissions(
        "user",
        [SimpleNamespace(permission="submissions:moderate", effect="allow")],
    )
    assert user_perms == frozenset()


@pytest.mark.asyncio
async def test_five_roles_endpoints_support_scope_and_denied_audit_logs():
    owner = _make_staff_user(username="rbac_owner", role="owner")
    admin = _make_staff_user(username="rbac_admin", role="admin")
    sub_admin = _make_staff_user(username="rbac_sub", role="sub_admin")
    support = _make_staff_user(username="rbac_support", role="support")
    user = _make_staff_user(username="rbac_user", role="user", mfa=False)

    db = _InMemoryRbacDB(owner, admin, sub_admin, support, user)
    # Give sub_admin ONLY submissions:read + dashboard:metrics.read initially
    db.add(UserPermissionOverride(id=uuid4(), user_id=sub_admin.id, permission="dashboard:metrics.read", effect="allow"))
    db.add(UserPermissionOverride(id=uuid4(), user_id=sub_admin.id, permission="submissions:read", effect="allow"))
    db.add(UserPermissionOverride(id=uuid4(), user_id=sub_admin.id, permission="wallpapers:delete", effect="deny"))

    app.dependency_overrides[get_db] = lambda: db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
            # 1. /auth/me returns server-authoritative permissions & dashboard_scope for all 5 roles
            for actor, expected_scope in (
                (owner, "owner"),
                (admin, "admin"),
                (sub_admin, "sub_admin"),
                (support, "support"),
                (user, "user"),
            ):
                me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {_staff_token(actor)}"})
                assert me.status_code == 200
                me_user = me.json()["data"]
                assert me_user["dashboard_scope"] == expected_scope
                if actor is sub_admin:
                    assert me_user["permissions"] == ["dashboard:metrics.read", "submissions:read"]
                elif actor is support:
                    assert set(me_user["permissions"]) == SUPPORT_PERMISSIONS
                elif actor is user:
                    assert me_user["permissions"] == []
                elif actor is owner:
                    assert set(me_user["permissions"]) == ALL_PERMISSIONS

            # 2. Support scope: allowed reads pass, mutations/admin oversight/audit logs rejected 403 & audited
            sup_hdr = {"Authorization": f"Bearer {_staff_token(support)}"}
            assert (await client.get("/api/admin/dashboard", headers=sup_hdr)).status_code == 200
            assert (await client.get("/api/admin/users", headers=sup_hdr)).status_code == 200
            assert (await client.get("/api/admin/submissions", headers=sup_hdr)).status_code == 200

            assert (
                await client.patch(
                    "/api/admin/submissions/wall-123",
                    headers=sup_hdr,
                    json={"action": "approve"},
                )
            ).status_code == 403
            assert (await client.delete("/api/admin/wallpapers/wall-123", headers=sup_hdr)).status_code == 403
            assert (
                await client.post("/api/admin/categories", headers=sup_hdr, json={"name": "X", "slug": "x"})
            ).status_code == 403
            assert (await client.get("/api/admin/audit-logs", headers=sup_hdr)).status_code == 403
            assert (
                await client.patch(f"/api/admin/users/{user.id}", headers=sup_hdr, json={"is_active": False})
            ).status_code == 403

            # 3. Normal user blocked from all admin endpoints
            usr_hdr = {"Authorization": f"Bearer {_staff_token(user, mfa_verified=False)}"}
            assert (await client.get("/api/admin/dashboard", headers=usr_hdr)).status_code == 403
            assert (await client.get("/api/admin/permissions/registry", headers=usr_hdr)).status_code == 403

            # 4. Admin can read audit logs & users, CANNOT inspect/modify sub-admin permissions or reset MFA
            adm_hdr = {"Authorization": f"Bearer {_staff_token(admin)}"}
            assert (await client.get("/api/admin/dashboard", headers=adm_hdr)).status_code == 200
            assert (await client.get("/api/admin/audit-logs", headers=adm_hdr)).status_code == 200
            assert (await client.get(f"/api/admin/users/{sub_admin.id}/permissions", headers=adm_hdr)).status_code == 403
            assert (
                await client.put(
                    f"/api/admin/users/{sub_admin.id}/permissions",
                    headers=adm_hdr,
                    json={"allow": ["submissions:moderate"], "deny": []},
                )
            ).status_code == 403
            assert (
                await client.post(f"/api/admin/users/{user.id}/mfa/reset", headers=adm_hdr, json={"reason": "test"})
            ).status_code == 403

            # 5. Sub-admin with custom grants can read submissions/dashboard, blocked on delete & audit-logs
            sub_hdr = {"Authorization": f"Bearer {_staff_token(sub_admin)}"}
            assert (await client.get("/api/admin/submissions", headers=sub_hdr)).status_code == 200
            assert (await client.delete("/api/admin/wallpapers/wall-123", headers=sub_hdr)).status_code == 403
            assert (await client.get("/api/admin/audit-logs", headers=sub_hdr)).status_code == 403

            # Verify persistent denied privileged operations were logged in admin_audit_logs
            denied_logs = [log for log in db.audit_logs if log.action == "rbac.access_denied"]
            assert len(denied_logs) >= 6
            logs_res = await client.get("/api/admin/audit-logs?action=rbac.access_denied", headers={"Authorization": f"Bearer {_staff_token(owner)}"})
            assert logs_res.status_code == 200
            assert logs_res.json()["data"]["total"] == len(denied_logs)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_owner_delegation_session_revocation_idor_escalation_and_mfa():
    owner = _make_staff_user(username="only_owner", role="owner")
    admin = _make_staff_user(username="op_admin", role="admin")
    sub_admin = _make_staff_user(username="op_sub", role="sub_admin")
    other_sub = _make_staff_user(username="other_sub", role="sub_admin")
    support = _make_staff_user(username="op_support", role="support")
    plain_user = _make_staff_user(username="plain_user", role="user", mfa=False)

    db = _InMemoryRbacDB(owner, admin, sub_admin, other_sub, support, plain_user)
    old_sub_sess = UserSession(
        id=uuid4(),
        user_id=sub_admin.id,
        family_id=uuid4(),
        token_hash=hash_opaque_token(f"ref-{uuid4().hex}"),
        csrf_token_hash=hash_opaque_token(f"csrf-{uuid4().hex}"),
        token_version=sub_admin.token_version,
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        mfa_verified_at=datetime.now(timezone.utc),
    )
    db.add(old_sub_sess)
    old_sub_token = _staff_token(sub_admin)

    app.dependency_overrides[get_db] = lambda: db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
            # 1. Non-MFA token rejected for every privileged role including sub_admin and support
            for staff in (owner, admin, sub_admin, support):
                bad = await client.get(
                    "/api/auth/me",
                    headers={"Authorization": f"Bearer {_staff_token(staff, mfa_verified=False)}"},
                )
                assert bad.status_code == 403
                assert bad.json()["error"]["code"] == "MFA_REQUIRED"

            own_hdr = {"Authorization": f"Bearer {_staff_token(owner)}"}

            # 2. Owner cannot delegate owner-only permissions or grant unknown/ambiguous keys
            assert (
                await client.put(
                    f"/api/admin/users/{sub_admin.id}/permissions",
                    headers=own_hdr,
                    json={"allow": ["users:roles.manage"], "deny": []},
                )
            ).status_code == 403
            assert (
                await client.put(
                    f"/api/admin/users/{sub_admin.id}/permissions",
                    headers=own_hdr,
                    json={"allow": ["totally:fake.perm"], "deny": []},
                )
            ).status_code == 422
            assert (
                await client.put(
                    f"/api/admin/users/{sub_admin.id}/permissions",
                    headers=own_hdr,
                    json={"allow": ["audit:logs.read"], "deny": ["audit:logs.read"]},
                )
            ).status_code == 422

            # 3. Non-sub_admin targets rejected (cannot attach custom grants to user/admin/owner)
            assert (
                await client.put(
                    f"/api/admin/users/{plain_user.id}/permissions",
                    headers=own_hdr,
                    json={"allow": ["submissions:moderate"], "deny": []},
                )
            ).status_code == 409
            assert (
                await client.put(
                    f"/api/admin/users/{owner.id}/permissions",
                    headers=own_hdr,
                    json={"allow": ["dashboard:metrics.read"], "deny": []},
                )
            ).status_code == 409

            # 4. IDOR / privilege escalation checks
            sub_hdr = {"Authorization": f"Bearer {old_sub_token}"}
            assert (
                await client.put(
                    f"/api/admin/users/{other_sub.id}/permissions",
                    headers=sub_hdr,
                    json={"allow": ["submissions:moderate"], "deny": []},
                )
            ).status_code == 403
            assert (
                await client.put(
                    f"/api/admin/users/{sub_admin.id}/permissions",
                    headers=sub_hdr,
                    json={"allow": ["submissions:moderate"], "deny": []},
                )
            ).status_code == 403
            assert (
                await client.patch(
                    f"/api/admin/users/{plain_user.id}",
                    headers={"Authorization": f"Bearer {_staff_token(plain_user, mfa_verified=False)}"},
                    json={"role": "owner"},
                )
            ).status_code == 403

            # 5. Owner grants permissions + explicit denial to sub_admin -> revokes old sessions & bumps token_version!
            grant_res = await client.put(
                f"/api/admin/users/{sub_admin.id}/permissions",
                headers=own_hdr,
                json={
                    "allow": ["dashboard:metrics.read", "audit:logs.read"],
                    "deny": ["wallpapers:delete"],
                    "reason": "Night shift auditor delegation",
                },
            )
            assert grant_res.status_code == 200
            gdata = grant_res.json()["data"]
            assert gdata["allow"] == ["audit:logs.read", "dashboard:metrics.read"]
            assert gdata["deny"] == ["wallpapers:delete"]
            assert gdata["effective_permissions"] == ["audit:logs.read", "dashboard:metrics.read"]
            assert gdata["sessions_invalidated"] is True
            assert gdata["token_version"] == 1
            assert old_sub_sess.revoked_at is not None

            # Old sub_admin token immediately fails 401
            assert (await client.get("/api/admin/dashboard", headers=sub_hdr)).status_code == 401

            # New sub_admin token works on granted endpoints & fails on explicit deny / ungranted
            new_sub_hdr = {"Authorization": f"Bearer {_staff_token(sub_admin)}"}
            assert (await client.get("/api/admin/dashboard", headers=new_sub_hdr)).status_code == 200
            assert (await client.get("/api/admin/audit-logs", headers=new_sub_hdr)).status_code == 200
            assert (await client.delete("/api/admin/wallpapers/wall-123", headers=new_sub_hdr)).status_code == 403

            # 6. Last active Owner protection still strictly enforced
            with pytest.raises(APIError_or_assert()):
                await apply_user_security_change(
                    db,
                    actor=owner,
                    target=owner,
                    updates={"role": "admin"},
                )

            # 7. Demoting sub_admin to user clears overrides and revokes sessions again
            demote = await client.patch(
                f"/api/admin/users/{sub_admin.id}",
                headers=own_hdr,
                json={"role": "user", "reason": "Rotation ended"},
            )
            assert demote.status_code == 200
            assert sub_admin.role == "user"
            assert sub_admin.token_version == 2
            assert len(db.overrides) == 0
    finally:
        app.dependency_overrides.clear()


def APIError_or_assert():
    from app.core.exceptions import APIError

    return APIError


def test_frontend_rbac_dashboard_navigation_groundwork():
    root = Path(__file__).resolve().parents[2]
    index_html = (root / "index.html").read_text(encoding="utf-8")
    auth_js = (root / "js" / "auth.js").read_text(encoding="utf-8")
    api_js = (root / "js" / "api.js").read_text(encoding="utf-8")
    app_js = (root / "js" / "app.js").read_text(encoding="utf-8")

    assert "user-dropdown-role-badge" in index_html
    assert "user-dropdown-workspace-nav" in index_html
    for dashboard_label in (
        "Owner Dashboard",
        "Admin Dashboard",
        "Sub-Admin Dashboard",
        "Support Dashboard",
        "User Dashboard",
    ):
        assert dashboard_label in auth_js
    for helper in ("getPermissions", "hasPermission", "hasAnyPermission", "getDashboardScope", "getDashboardNavModel"):
        assert helper in auth_js
    for admin_api in ("getPermissionRegistry", "getUserPermissions", "updateUserPermissions", "listAuditLogs"):
        assert admin_api in api_js
    assert "getDashboardNavModel" in app_js
    assert "animewall:workspace-navigate" in app_js

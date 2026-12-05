"""Regression and security tests for Phase 1: HttpOnly cookie sessions, refresh rotation, CSRF, and CSP."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
import pytest

from app.core.config import Settings, settings
from app.database import get_db
from app.main import app, create_app
from app.models.session import UserSession
from app.models.user import User
from app.services.rate_limit import reset_rate_limiter_state
from app.services.security import hash_password
from app.services.sessions import hash_opaque_token
from app.services.tokens import decode_access_token

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_PASSWORD = "Phase1-Secure-Password-123!"


class _InMemoryAuthDB:
    """Minimal async DB session supporting User + UserSession SQLAlchemy operations in tests."""

    def __init__(self, user: User | SimpleNamespace):
        self.user = user
        self.sessions: dict[UUID, UserSession] = {}

    async def scalar(self, stmt):
        sql = str(stmt)
        if "FROM user_sessions" in sql:
            params = stmt.compile().params
            for val in params.values():
                if isinstance(val, UUID) and val in self.sessions:
                    sess = self.sessions[val]
                    sess.user = self.user
                    return sess
                if isinstance(val, str):
                    for sess in self.sessions.values():
                        if str(sess.id) == val or sess.token_hash == val:
                            sess.user = self.user
                            return sess
            return None
        if "FROM users" in sql:
            return self.user
        return None

    async def execute(self, stmt):
        sql = str(stmt)
        if sql.startswith("UPDATE user_sessions"):
            params = stmt.compile().params
            now = datetime.now(timezone.utc)
            revoked_at = params.get("revoked_at", now)
            reason = params.get("revocation_reason", "revoked")
            # Collect targeted family IDs from compiled params
            target_families = set()
            for val in params.values():
                if isinstance(val, UUID):
                    target_families.add(val)
                elif isinstance(val, (list, tuple, set)):
                    for inner in val:
                        if isinstance(inner, UUID):
                            target_families.add(inner)
            for sess in self.sessions.values():
                if sess.revoked_at is None and (not target_families or sess.family_id in target_families):
                    sess.revoked_at = revoked_at
                    sess.revocation_reason = reason
            return SimpleNamespace(rowcount=1)
        return SimpleNamespace(scalar_one_or_none=lambda: self.user)

    def add(self, obj):
        if isinstance(obj, UserSession):
            obj.user = self.user
            self.sessions[obj.id] = obj

    async def flush(self):
        return None

    async def commit(self):
        return None


def _make_user(*, role: str = "user") -> User:
    return User(
        id=uuid4(),
        username="phase1_tester",
        email="phase1@example.com",
        password_hash=hash_password(TEST_PASSWORD),
        role=role,
        token_version=0,
        is_active=True,
    )


@pytest.fixture(autouse=True)
def _reset_limits():
    reset_rate_limiter_state()
    yield
    app.dependency_overrides.clear()
    reset_rate_limiter_state()


def test_frontend_removes_jwt_storage_and_bearer_handling():
    auth_js = (REPO_ROOT / "js" / "auth.js").read_text(encoding="utf-8")
    api_js = (REPO_ROOT / "js" / "api.js").read_text(encoding="utf-8")

    # Never write JWTs into sessionStorage or localStorage
    assert "sessionStorage.setItem(TOKEN_KEY" not in auth_js
    assert "localStorage.setItem('animewall_token'" not in auth_js
    assert "sessionStorage.setItem('animewall_token'" not in auth_js
    # Proactively scrubs any legacy token key
    assert "removeItem('animewall_token')" in auth_js
    assert "removeItem('animewall_token')" in api_js
    # No Bearer authorization header in browser API module; sends cookie credentials & CSRF
    assert "Bearer ${token}" not in api_js
    assert "credentials: 'include'" in api_js
    assert "'X-CSRF-Token'" in api_js
    assert "aw_csrf" in api_js


def test_nginx_csp_and_index_html_have_no_unsafe_eval_or_inline_handlers():
    index_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"\son[a-z]+\s*=", index_html, re.IGNORECASE)
    # Only external <script src=...> tags permitted, zero inline <script> blocks
    inline_scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", index_html, re.IGNORECASE)
    assert inline_scripts == []

    nginx_dir = REPO_ROOT / "deploy" / "nginx"
    nginx_conf = "\n".join(
        [
            (nginx_dir / "animewall.conf.template").read_text(encoding="utf-8"),
            *(p.read_text(encoding="utf-8") for p in sorted((nginx_dir / "snippets").glob("*.conf"))),
        ]
    )
    assert "Content-Security-Policy" in nginx_conf
    assert "script-src 'self';" in nginx_conf
    assert "'unsafe-eval'" not in nginx_conf
    assert "object-src 'none'" in nginx_conf
    assert "frame-ancestors 'none'" in nginx_conf
    assert "base-uri 'self'" in nginx_conf
    assert "form-action 'self'" in nginx_conf


def test_production_cookie_secure_cannot_be_disabled():
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(
            database_url="postgresql+asyncpg://test_user:test_pass@127.0.0.1:5432/test_db",
            app_env="production",
            debug=False,
            jwt_secret_key="prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
            mfa_encryption_key=Fernet.generate_key().decode("ascii"),
            supabase_url="https://prodproj.supabase.co",
            supabase_service_role_key="sb-secret-prod-service-role-key-1234567890",
            cors_origins=["https://animewall.example"],
            rate_limit_enabled=True,
            rate_limit_backend="redis",
            rate_limit_redis_url="rediss://:redis-pass@redis.internal:6379/0",
            https_enabled=True,
            hsts_max_age_seconds=31536000,
            cookie_secure=False,
        )


@pytest.mark.asyncio
async def test_login_issues_hardened_httponly_samesite_and_prod_secure_cookies():
    user = _make_user(role="user")
    db = _InMemoryAuthDB(user)
    prod_settings = Settings(
        database_url="postgresql+asyncpg://test_user:test_pass@127.0.0.1:5432/test_db",
        app_env="production",
        debug=False,
        jwt_secret_key="prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
        mfa_encryption_key=Fernet.generate_key().decode("ascii"),
        supabase_url="https://prodproj.supabase.co",
        supabase_service_role_key="sb-secret-prod-service-role-key-1234567890",
        cors_origins=["https://animewall.example"],
        rate_limit_enabled=True,
        rate_limit_backend="memory" if False else "redis",
        rate_limit_redis_url="rediss://:redis-pass@redis.internal:6379/0",
        https_enabled=True,
        hsts_max_age_seconds=31536000,
    )
    prod_app = create_app(prod_settings)
    prod_app.dependency_overrides[get_db] = lambda: db

    async def _noop_rl(*_args, **_kwargs):
        return None

    with patch("app.routers.auth.enforce_login_rate_limit", side_effect=_noop_rl), patch(
        "app.services.sessions.settings", prod_settings
    ), patch("app.services.tokens.settings", prod_settings), patch(
        "app.routers.auth.settings", prod_settings
    ):
        async with AsyncClient(
            transport=ASGITransport(app=prod_app),
            base_url="https://api.animewall.example",
        ) as client:
            res = await client.post(
                "/api/auth/login",
                json={"email": user.email, "password": TEST_PASSWORD},
                headers={"Origin": "https://animewall.example"},
            )

    assert res.status_code == 200
    body = res.json()["data"]
    assert body["token_type"] == "cookie"
    assert "access_token" not in body
    assert "refresh_token" not in body
    assert res.headers.get("access-control-allow-origin") == "https://animewall.example"
    assert res.headers.get("access-control-allow-credentials") == "true"

    set_cookies = res.headers.get_list("set-cookie")
    by_name = {c.split("=", 1)[0]: c.lower() for c in set_cookies}
    assert "aw_access" in by_name
    assert "httponly" in by_name["aw_access"]
    assert "secure" in by_name["aw_access"]
    assert "samesite=lax" in by_name["aw_access"]
    assert "path=/" in by_name["aw_access"]

    assert "aw_refresh" in by_name
    assert "httponly" in by_name["aw_refresh"]
    assert "secure" in by_name["aw_refresh"]
    assert "samesite=strict" in by_name["aw_refresh"]
    assert "path=/api/auth" in by_name["aw_refresh"]

    assert "aw_csrf" in by_name
    assert "httponly" not in by_name["aw_csrf"]
    assert "secure" in by_name["aw_csrf"]
    assert "samesite=lax" in by_name["aw_csrf"]

    # DB stores only opaque hash, never raw refresh token
    raw_refresh = res.cookies["aw_refresh"]
    stored = next(iter(db.sessions.values()))
    assert stored.token_hash != raw_refresh
    assert stored.token_hash == hash_opaque_token(raw_refresh)


@pytest.mark.asyncio
async def test_csrf_missing_mismatch_and_untrusted_origin_rejected():
    user = _make_user()
    db = _InMemoryAuthDB(user)
    app.dependency_overrides[get_db] = lambda: db

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        login_res = await client.post(
            "/api/auth/login",
            json={"email": user.email, "password": TEST_PASSWORD},
            headers={"Origin": "http://127.0.0.1:5500"},
        )
        assert login_res.status_code == 200
        csrf_token = login_res.cookies["aw_csrf"]

        # 1. Missing X-CSRF-Token header -> 403
        no_header = await client.post(
            "/api/auth/refresh",
            headers={"Origin": "http://localhost"},
        )
        assert no_header.status_code == 403
        assert no_header.json()["error"]["code"] == "CSRF_TOKEN_INVALID"

        # 2. Untrusted Origin -> 403
        bad_origin = await client.post(
            "/api/auth/refresh",
            headers={"Origin": "https://evil.example", "X-CSRF-Token": csrf_token},
        )
        assert bad_origin.status_code == 403
        assert bad_origin.json()["error"]["code"] == "CSRF_ORIGIN_INVALID"

        # 3. Untrusted Referer without Origin -> 403
        bad_referer = await client.post(
            "/api/auth/refresh",
            headers={"Referer": "https://evil.example/attack.html", "X-CSRF-Token": csrf_token},
        )
        assert bad_referer.status_code == 403
        assert bad_referer.json()["error"]["code"] == "CSRF_ORIGIN_INVALID"

        # 4. Attacker-tossed matching cookie+header pair that is NOT bound to session csrf_h -> 403
        forged_csrf = "attacker-forged-csrf-token-value"
        client.cookies.set("aw_csrf", forged_csrf)
        tossed = await client.post(
            "/api/auth/refresh",
            headers={"Origin": "http://localhost", "X-CSRF-Token": forged_csrf},
        )
        assert tossed.status_code == 403
        assert tossed.json()["error"]["code"] == "CSRF_TOKEN_INVALID"


@pytest.mark.asyncio
async def test_refresh_rotation_reuse_detection_and_logout_revocation():
    user = _make_user()
    db = _InMemoryAuthDB(user)
    app.dependency_overrides[get_db] = lambda: db

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        login_res = await client.post(
            "/api/auth/login",
            json={"email": user.email, "password": TEST_PASSWORD},
            headers={"Origin": "http://localhost"},
        )
        assert login_res.status_code == 200
        old_refresh = login_res.cookies["aw_refresh"]
        old_csrf = login_res.cookies["aw_csrf"]

        # Authenticated GET /api/auth/me works via HttpOnly cookie alone
        me_ok = await client.get("/api/auth/me")
        assert me_ok.status_code == 200
        assert me_ok.json()["data"]["email"] == user.email

        # Rotate refresh token once cleanly
        rot_res = await client.post(
            "/api/auth/refresh",
            headers={"Origin": "http://localhost", "X-CSRF-Token": old_csrf},
        )
        assert rot_res.status_code == 200
        new_refresh = rot_res.cookies["aw_refresh"]
        new_csrf = rot_res.cookies["aw_csrf"]
        new_access = rot_res.cookies["aw_access"]
        assert new_refresh != old_refresh
        assert new_csrf != old_csrf
        assert len(db.sessions) == 2

        # Replay OLD rotated refresh token -> REUSE DETECTED, revokes ENTIRE family!
        client.cookies.set("aw_refresh", old_refresh)
        client.cookies.set("aw_csrf", old_csrf)
        reuse_res = await client.post(
            "/api/auth/refresh",
            headers={"Origin": "http://localhost", "X-CSRF-Token": old_csrf},
        )
        assert reuse_res.status_code == 401
        assert reuse_res.json()["error"]["code"] == "SESSION_REVOKED"
        assert all(s.revoked_at is not None for s in db.sessions.values())

        # Subsequent attempt with the newer rotated refresh & access token must ALSO be rejected!
        client.cookies.set("aw_refresh", new_refresh)
        client.cookies.set("aw_csrf", new_csrf)
        client.cookies.set("aw_access", new_access)
        blocked_me = await client.get("/api/auth/me")
        assert blocked_me.status_code == 401

        blocked_refresh = await client.post(
            "/api/auth/refresh",
            headers={"Origin": "http://localhost", "X-CSRF-Token": new_csrf},
        )
        assert blocked_refresh.status_code == 401


@pytest.mark.asyncio
async def test_expired_session_and_logout_clear_cookies_and_revoke_access():
    user = _make_user()
    db = _InMemoryAuthDB(user)
    app.dependency_overrides[get_db] = lambda: db

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        login_res = await client.post(
            "/api/auth/login",
            json={"email": user.email, "password": TEST_PASSWORD},
            headers={"Origin": "http://localhost"},
        )
        assert login_res.status_code == 200
        csrf_1 = login_res.cookies["aw_csrf"]
        access_1 = login_res.cookies["aw_access"]

        # Logout revokes DB session, bumps token_version, clears cookies
        logout_res = await client.post(
            "/api/auth/logout",
            headers={"Origin": "http://localhost", "X-CSRF-Token": csrf_1},
        )
        assert logout_res.status_code == 200
        assert logout_res.json()["data"]["logged_out"] is True
        assert user.token_version == 1
        assert all(s.revoked_at is not None for s in db.sessions.values())

        # Replaying old access cookie after logout fails with 401
        client.cookies.set("aw_access", access_1)
        assert (await client.get("/api/auth/me")).status_code == 401

        # Fresh login + forced DB session expiry -> refresh rejected with 401 SESSION_EXPIRED
        login_2 = await client.post(
            "/api/auth/login",
            json={"email": user.email, "password": TEST_PASSWORD},
            headers={"Origin": "http://localhost"},
        )
        csrf_2 = login_2.cookies["aw_csrf"]
        newest_sess = [s for s in db.sessions.values() if s.revoked_at is None][0]
        newest_sess.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)

        assert (await client.get("/api/auth/me")).status_code == 401
        exp_refresh = await client.post(
            "/api/auth/refresh",
            headers={"Origin": "http://localhost", "X-CSRF-Token": csrf_2},
        )
        assert exp_refresh.status_code == 401
        assert exp_refresh.json()["error"]["code"] == "SESSION_EXPIRED"


def test_cors_preflight_allows_csrf_header_with_credentials():
    cors_settings = Settings(
        database_url="postgresql+asyncpg://test_user:test_pass@127.0.0.1:5432/test_db",
        app_env="production",
        debug=False,
        jwt_secret_key="prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
        mfa_encryption_key=Fernet.generate_key().decode("ascii"),
        supabase_url="https://prodproj.supabase.co",
        supabase_service_role_key="sb-secret-prod-service-role-key-1234567890",
        cors_origins=["https://animewall.example"],
        rate_limit_enabled=True,
        rate_limit_backend="redis",
        rate_limit_redis_url="rediss://:redis-pass@redis.internal:6379/0",
        https_enabled=True,
        hsts_max_age_seconds=31536000,
    )
    preflight_app = create_app(cors_settings)
    transport = ASGITransport(app=preflight_app)

    async def _run():
        async with AsyncClient(transport=transport, base_url="https://api.animewall.example") as client:
            ok = await client.options(
                "/api/auth/refresh",
                headers={
                    "Origin": "https://animewall.example",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
                },
            )
            blocked = await client.options(
                "/api/auth/refresh",
                headers={
                    "Origin": "https://evil.example",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
                },
            )
            return ok, blocked

    import asyncio

    ok, blocked = asyncio.run(_run())
    assert ok.status_code == 200
    assert ok.headers.get("access-control-allow-origin") == "https://animewall.example"
    assert ok.headers.get("access-control-allow-credentials") == "true"
    assert "x-csrf-token" in ok.headers.get("access-control-allow-headers", "").lower()
    assert blocked.status_code == 400

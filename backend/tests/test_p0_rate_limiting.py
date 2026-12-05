"""Regression tests for P0.2: Multi-Worker Rate Limiting & Trusted Proxy IP Detection."""
from __future__ import annotations

import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from PIL import Image
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings
from app.core.exceptions import APIError
from app.database import get_db
from app.dependencies import get_current_user, get_optional_current_user
from app.main import app
from app.services.rate_limit import (
    InMemoryRateLimitBackend,
    RateLimiter,
    RedisRateLimitBackend,
    resolve_client_ip,
    set_rate_limiter,
)
from app.services.security import hash_password


def _make_settings(**overrides) -> Settings:
    app_env = overrides.get("app_env", "test")
    is_prod_like = app_env in {"production", "staging"}
    defaults = {
        "database_url": "postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
        "jwt_secret_key": (
            "prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3"
            if is_prod_like
            else "unit-test-only-secret-key-32-chars-minimum-123456789"
        ),
        "app_env": app_env,
        "mfa_encryption_key": Fernet.generate_key().decode("ascii") if is_prod_like else None,
        "cors_origins": ["https://animewall.example"] if is_prod_like else ["http://localhost"],
        "rate_limit_enabled": True,
        "rate_limit_backend": "redis" if is_prod_like else "memory",
        "rate_limit_redis_url": "redis://redis.internal:6379/0" if is_prod_like else None,
        "supabase_url": "https://prodproj.supabase.co" if is_prod_like else None,
        "supabase_service_role_key": "sb-secret-prod-service-role-key-1234567890" if is_prod_like else None,
        "trusted_proxy_hosts": [],
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _make_png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (320, 320), color=(12, 34, 56)).save(buf, format="PNG")
    return buf.getvalue()


def _make_asgi_request(*, peer_host: str = "203.0.113.50", headers: list[tuple[bytes, bytes]] | None = None) -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/auth/login",
        "headers": headers or [],
        "client": (peer_host, 50000),
    }
    return Request(scope)


class _DummyBegin:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeAuthDB:
    def __init__(self, user=None):
        self.user = user
        self.added = None

    def begin(self):
        return _DummyBegin()

    async def scalar(self, _stmt):
        return self.user

    def add(self, obj):
        self.added = obj

    async def flush(self):
        if self.added is not None and getattr(self.added, "id", None) is None:
            self.added.id = uuid4()


class _FakeExecuteDB:
    def __init__(self, *, rowcount: int = 1, subscriber=None):
        self.rowcount = rowcount
        self.subscriber = subscriber
        self.added = []
        self.commits = 0

    async def scalar(self, _stmt):
        return self.subscriber

    async def execute(self, _stmt):
        return SimpleNamespace(rowcount=self.rowcount)

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        return None


def _override_db(session):
    async def _get_db():
        yield session

    app.dependency_overrides[get_db] = _get_db


@pytest.mark.asyncio
async def test_login_rate_limit_returns_429_with_retry_after_and_no_enumeration():
    fake_settings = _make_settings(
        rate_limit_login_ip_limit=5,
        rate_limit_login_ip_window_seconds=300,
        rate_limit_login_account_limit=5,
        rate_limit_login_account_window_seconds=300,
    )
    set_rate_limiter(RateLimiter(app_settings=fake_settings))

    # Compare unknown email vs existing account with wrong password: both behave identically.
    _override_db(_FakeAuthDB(user=None))
    try:
        async with AsyncClient(transport=ASGITransport(app=app, client=("198.51.100.1", 4000)), base_url="http://test") as client:
            for attempt in range(5):
                resp = await client.post(
                    "/api/auth/login",
                    json={"email": f"unknown{attempt}@example.com", "password": "WrongPassword123!"},
                )
                assert resp.status_code == 401
                assert resp.json()["error"]["code"] == "INVALID_CREDENTIALS"

            blocked = await client.post(
                "/api/auth/login",
                json={"email": "unknown99@example.com", "password": "WrongPassword123!"},
            )
            assert blocked.status_code == 429
            assert int(blocked.headers["Retry-After"]) >= 1
            assert blocked.headers["X-RateLimit-Remaining"] == "0"
            body = blocked.json()
            assert body["error"]["code"] == "RATE_LIMIT_EXCEEDED"
            assert body["error"]["request_id"]
    finally:
        app.dependency_overrides.clear()

    # Now test per-account limit across distinct IPs for an existing user and normalized email.
    set_rate_limiter(RateLimiter(app_settings=fake_settings))
    existing_user = SimpleNamespace(
        id=uuid4(),
        username="stoic_user",
        email="alice@example.com",
        password_hash=hash_password("CorrectPassword123!"),
        role="user",
        token_version=0,
        is_active=True,
    )
    _override_db(_FakeAuthDB(user=existing_user))
    try:
        for idx in range(5):
            async with AsyncClient(transport=ASGITransport(app=app, client=(f"198.51.100.{10 + idx}", 4000)), base_url="http://test") as client:
                resp = await client.post(
                    "/api/auth/login",
                    json={"email": "ALICE@Example.com", "password": "WrongPassword123!"},
                )
                assert resp.status_code == 401

        async with AsyncClient(transport=ASGITransport(app=app, client=("198.51.100.99", 4000)), base_url="http://test") as client:
            blocked_account = await client.post(
                "/api/auth/login",
                json={"email": "alice@example.com", "password": "CorrectPassword123!"},
            )
            assert blocked_account.status_code == 429
            assert int(blocked_account.headers["Retry-After"]) >= 1

            # Different account from a fresh IP still works cleanly.
            other_resp = await client.post(
                "/api/auth/login",
                json={"email": "bob@example.com", "password": "WrongPassword123!"},
            )
            assert other_resp.status_code == 401
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_register_rate_limit_and_window_expiry_recovery():
    now = [1000.0]
    memory = InMemoryRateLimitBackend(clock=lambda: now[0], wall_clock=lambda: now[0])
    fake_settings = _make_settings(rate_limit_register_ip_limit=5, rate_limit_register_ip_window_seconds=60)
    set_rate_limiter(RateLimiter(app_settings=fake_settings, memory_backend=memory))
    _override_db(_FakeAuthDB(user=None))

    try:
        async with AsyncClient(transport=ASGITransport(app=app, client=("192.0.2.5", 5000)), base_url="http://test") as client:
            for idx in range(5):
                resp = await client.post(
                    "/api/auth/register",
                    json={
                        "username": f"user_rl_{idx}",
                        "email": f"user_rl_{idx}@example.com",
                        "password": "AnimeWall-Test-Password-123!",
                    },
                )
                assert resp.status_code == 201

            blocked = await client.post(
                "/api/auth/register",
                json={
                    "username": "user_rl_blocked",
                    "email": "user_rl_blocked@example.com",
                    "password": "AnimeWall-Test-Password-123!",
                },
            )
            assert blocked.status_code == 429
            assert int(blocked.headers["Retry-After"]) == 60

            # Advance clock past the 60s window; quota resets cleanly.
            now[0] += 61.0
            recovered = await client.post(
                "/api/auth/register",
                json={
                    "username": "user_rl_ok",
                    "email": "user_rl_ok@example.com",
                    "password": "AnimeWall-Test-Password-123!",
                },
            )
            assert recovered.status_code == 201
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_submissions_enforce_per_user_and_aggregate_ip_limits():
    fake_settings = _make_settings(
        rate_limit_submission_user_limit=2,
        rate_limit_submission_user_window_seconds=3600,
        rate_limit_submission_ip_limit=3,
        rate_limit_submission_ip_window_seconds=3600,
    )
    set_rate_limiter(RateLimiter(app_settings=fake_settings))

    user_a = SimpleNamespace(id=uuid4(), role="user", is_active=True)
    user_b = SimpleNamespace(id=uuid4(), role="user", is_active=True)
    active_user = [user_a]

    class _FailCategoryDB:
        async def scalar(self, _stmt):
            return None

    async def _get_user():
        return active_user[0]

    _override_db(_FailCategoryDB())
    app.dependency_overrides[get_current_user] = _get_user
    png_bytes = _make_png_bytes()

    try:
        async with AsyncClient(transport=ASGITransport(app=app, client=("198.51.100.44", 7000)), base_url="http://test") as client:
            for _ in range(2):
                resp = await client.post(
                    "/api/submissions",
                    data={"title": "Test Wall", "anime_name": "Test", "license_name": "Original"},
                    files={"file": ("wall.png", png_bytes, "image/png")},
                )
                assert resp.status_code == 404  # Reached category validation (passed rate limit)

            # 3rd submission by user A hits per-user limit (2) -> 429 before touching form/DB.
            blocked_user = await client.post(
                "/api/submissions",
                data={"title": "Test Wall", "anime_name": "Test", "license_name": "Original"},
                files={"file": ("wall.png", png_bytes, "image/png")},
            )
            assert blocked_user.status_code == 429
            assert int(blocked_user.headers["Retry-After"]) >= 1

            # Switch to user B on the SAME IP: 1 request succeeds (aggregate IP count reaches 3).
            active_user[0] = user_b
            allowed_user_b = await client.post(
                "/api/submissions",
                data={"title": "Test Wall", "anime_name": "Test", "license_name": "Original"},
                files={"file": ("wall.png", png_bytes, "image/png")},
            )
            assert allowed_user_b.status_code == 404

            # User B's 2nd request on the same IP exceeds aggregate IP limit (3) -> 429!
            blocked_ip = await client.post(
                "/api/submissions",
                data={"title": "Test Wall", "anime_name": "Test", "license_name": "Original"},
                files={"file": ("wall.png", png_bytes, "image/png")},
            )
            assert blocked_ip.status_code == 429
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_views_downloads_and_newsletter_rate_limits():
    fake_settings = _make_settings(
        rate_limit_view_ip_limit=3,
        rate_limit_view_ip_window_seconds=60,
        rate_limit_download_limit=2,
        rate_limit_download_window_seconds=60,
        rate_limit_newsletter_ip_limit=3,
        rate_limit_newsletter_ip_window_seconds=3600,
        rate_limit_newsletter_email_limit=1,
        rate_limit_newsletter_email_window_seconds=3600,
    )
    set_rate_limiter(RateLimiter(app_settings=fake_settings))

    db = _FakeExecuteDB(rowcount=1, subscriber=SimpleNamespace(status="pending"))
    _override_db(db)

    user_a = SimpleNamespace(id=uuid4(), role="user", is_active=True)
    current_opt_user = [None]

    async def _get_opt_user():
        return current_opt_user[0]

    app.dependency_overrides[get_optional_current_user] = _get_opt_user

    try:
        # Views: per IP
        async with AsyncClient(transport=ASGITransport(app=app, client=("203.0.113.1", 8000)), base_url="http://test") as client:
            for _ in range(3):
                r = await client.post("/api/wallpapers/wall-abc123/views")
                assert r.status_code == 202
            r_blocked = await client.post("/api/wallpapers/wall-abc123/views")
            assert r_blocked.status_code == 429

        # Different IP still has full view quota
        async with AsyncClient(transport=ASGITransport(app=app, client=("203.0.113.2", 8000)), base_url="http://test") as client:
            assert (await client.post("/api/wallpapers/wall-abc123/views")).status_code == 202

        # Downloads: anonymous IP fallback stops at 2
        with patch("app.routers.wallpapers.create_signed_image_url", AsyncMock(return_value="https://signed.example/test")):
            db.subscriber = None
            async with AsyncClient(transport=ASGITransport(app=app, client=("203.0.113.3", 8000)), base_url="http://test") as client:
                for _ in range(2):
                    res = await client.post("/api/wallpapers/wall-missing/downloads")
                    assert res.status_code == 404  # wallpaper lookup only runs when allowed
                res_blocked = await client.post("/api/wallpapers/wall-missing/downloads")
                assert res_blocked.status_code == 429

            # Authenticated user on same IP gets dedicated user bucket (2 allowed, 3rd -> 429)
            current_opt_user[0] = user_a
            async with AsyncClient(transport=ASGITransport(app=app, client=("203.0.113.3", 8000)), base_url="http://test") as client:
                assert (await client.post("/api/wallpapers/wall-missing/downloads")).status_code == 404
                assert (await client.post("/api/wallpapers/wall-missing/downloads")).status_code == 404
                assert (await client.post("/api/wallpapers/wall-missing/downloads")).status_code == 429

        # Newsletter: 1/hour per email across IPs AND 3/hour per IP across emails
        async with AsyncClient(transport=ASGITransport(app=app, client=("203.0.113.4", 8000)), base_url="http://test") as client:
            r1 = await client.post("/api/newsletter", json={"email": "one@example.com", "consent": True})
            assert r1.status_code == 202

        async with AsyncClient(transport=ASGITransport(app=app, client=("203.0.113.5", 8000)), base_url="http://test") as client:
            # Same email from another IP is blocked by email limit (1/hour)
            r_dup_email = await client.post("/api/newsletter", json={"email": "ONE@example.com", "consent": True})
            assert r_dup_email.status_code == 429

            # Distinct emails from IP .5 up to IP limit (3): total 3 including previous request?
            # Previous request from IP .5 already counted towards IP .5 (1/3), so 2 more succeed, 4th -> 429.
            assert (await client.post("/api/newsletter", json={"email": "two@example.com", "consent": True})).status_code == 202
            assert (await client.post("/api/newsletter", json={"email": "three@example.com", "consent": True})).status_code == 202
            assert (await client.post("/api/newsletter", json={"email": "four@example.com", "consent": True})).status_code == 429
    finally:
        app.dependency_overrides.clear()


def test_spoofed_xff_ignored_and_trusted_proxy_resolved_right_to_left():
    untrusted_req = _make_asgi_request(
        peer_host="203.0.113.50",
        headers=[(b"x-forwarded-for", b"1.2.3.4, 198.51.100.77")],
    )
    assert resolve_client_ip(untrusted_req, trusted_proxy_hosts=["10.0.0.0/8"]) == "203.0.113.50"

    trusted_req = _make_asgi_request(
        peer_host="10.0.0.2",
        headers=[(b"x-forwarded-for", b"9.9.9.9, 198.51.100.88, 10.0.0.5")],
    )
    assert resolve_client_ip(trusted_req, trusted_proxy_hosts=["10.0.0.0/8"]) == "198.51.100.88"


def test_storage_keys_hash_sensitive_identities():
    memory = InMemoryRateLimitBackend()
    fake_settings = _make_settings()
    limiter = RateLimiter(app_settings=fake_settings, memory_backend=memory)
    set_rate_limiter(limiter)

    raw_email = "secret-user@example.com"
    raw_ip = "203.0.113.99"

    async def _run():
        from app.services.rate_limit import RateLimitRule

        await limiter.enforce(
            (
                RateLimitRule(scope="auth_login", key_kind="ip", identifier=raw_ip, limit=5, window_seconds=300),
                RateLimitRule(scope="auth_login", key_kind="account", identifier=raw_email, limit=5, window_seconds=300),
            )
        )

    asyncio.run(_run())
    keys = list(memory._entries.keys())
    assert len(keys) == 2
    for key in keys:
        assert raw_email not in key
        assert raw_ip not in key
        assert key.startswith("animewall:rl:auth_login:")


@pytest.mark.asyncio
async def test_redis_backend_atomic_lua_and_fail_closed_in_production():
    fake_redis = AsyncMock()
    fake_redis.eval = AsyncMock(side_effect=[[1, 60000], [6, 45000]])

    prod_settings = _make_settings(
        app_env="production",
        rate_limit_backend="redis",
        rate_limit_redis_url="redis://:supersecret@redis.internal:6379/0",
    )
    redis_backend = RedisRateLimitBackend(client=fake_redis)
    prod_limiter = RateLimiter(app_settings=prod_settings, redis_backend=redis_backend)

    from app.services.rate_limit import RateLimitRule

    rule = RateLimitRule(scope="auth_login", key_kind="ip", identifier="203.0.113.10", limit=5, window_seconds=60)
    decisions = await prod_limiter.enforce((rule,))
    assert decisions[0].allowed is True
    assert decisions[0].remaining == 4

    with pytest.raises(APIError) as blocked:
        await prod_limiter.enforce((rule,))
    assert blocked.value.status_code == 429
    assert blocked.value.headers["Retry-After"] == "45"

    # Redis connection error in production must fail closed (503), never silently disable limiting.
    failing_redis = AsyncMock()
    failing_redis.eval = AsyncMock(side_effect=RedisConnectionError("Redis down"))
    failing_prod_limiter = RateLimiter(
        app_settings=prod_settings,
        redis_backend=RedisRateLimitBackend(client=failing_redis),
    )
    with pytest.raises(APIError) as unavailable:
        await failing_prod_limiter.enforce((rule,))
    assert unavailable.value.status_code == 503
    assert unavailable.value.code == "RATE_LIMIT_STORAGE_UNAVAILABLE"

    # In development with fail_closed=False, Redis error safely falls back to local in-memory limiter.
    dev_settings = _make_settings(
        app_env="development",
        rate_limit_backend="redis",
        rate_limit_redis_url="redis://127.0.0.1:6379/0",
        rate_limit_fail_closed=False,
    )
    dev_limiter = RateLimiter(
        app_settings=dev_settings,
        redis_backend=RedisRateLimitBackend(client=failing_redis),
    )
    fallback_decisions = await dev_limiter.enforce((rule,))
    assert fallback_decisions[0].allowed is True

    # Production without configured Redis URL fails startup validation AND fails closed at runtime.
    with pytest.raises(ValueError, match="RATE_LIMIT_REDIS_URL"):
        _make_settings(app_env="production", rate_limit_backend="auto", rate_limit_redis_url=None)

    degraded_prod = _make_settings(app_env="production", rate_limit_backend="auto")
    degraded_prod.rate_limit_redis_url = None
    degraded_limiter = RateLimiter(app_settings=degraded_prod)
    with pytest.raises(APIError) as missing_storage:
        await degraded_limiter.enforce((rule,))
    assert missing_storage.value.status_code == 503


@pytest.mark.asyncio
async def test_concurrent_requests_respect_exact_quota_atomically():
    fake_settings = _make_settings(rate_limit_view_ip_limit=5, rate_limit_view_ip_window_seconds=60)
    set_rate_limiter(RateLimiter(app_settings=fake_settings))
    _override_db(_FakeExecuteDB(rowcount=1))

    try:
        async with AsyncClient(transport=ASGITransport(app=app, client=("203.0.113.77", 9000)), base_url="http://test") as client:
            responses = await asyncio.gather(
                *[client.post("/api/wallpapers/wall-conc/views") for _ in range(12)]
            )
        statuses = [r.status_code for r in responses]
        assert statuses.count(202) == 5
        assert statuses.count(429) == 7
    finally:
        app.dependency_overrides.clear()


def test_default_rate_limit_settings_match_production_defaults():
    defaults = Settings(
        database_url="postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
        app_env="production",
        jwt_secret_key="prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
        mfa_encryption_key=Fernet.generate_key().decode("ascii"),
        cors_origins=["https://animewall.example"],
        rate_limit_redis_url="redis://redis.internal:6379/0",
        supabase_url="https://prodproj.supabase.co",
        supabase_service_role_key="sb-secret-prod-service-role-key-1234567890",
    )
    assert defaults.rate_limit_login_ip_limit == 5
    assert defaults.rate_limit_login_ip_window_seconds == 300
    assert defaults.rate_limit_login_account_limit == 5
    assert defaults.rate_limit_login_account_window_seconds == 300
    assert defaults.rate_limit_register_ip_limit == 5
    assert defaults.rate_limit_register_ip_window_seconds == 3600
    assert defaults.rate_limit_submission_user_limit == 5
    assert defaults.rate_limit_submission_user_window_seconds == 3600
    assert defaults.rate_limit_submission_ip_limit == 10
    assert defaults.rate_limit_submission_ip_window_seconds == 3600
    assert defaults.rate_limit_view_ip_limit == 60
    assert defaults.rate_limit_view_ip_window_seconds == 60
    assert defaults.rate_limit_download_limit == 20
    assert defaults.rate_limit_download_window_seconds == 60
    assert defaults.rate_limit_newsletter_ip_limit == 3
    assert defaults.rate_limit_newsletter_ip_window_seconds == 3600
    assert defaults.rate_limit_newsletter_email_limit == 1
    assert defaults.rate_limit_newsletter_email_window_seconds == 3600
    assert defaults.effective_rate_limit_fail_closed is True

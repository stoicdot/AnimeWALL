"""Regression and integration tests for Milestone 7.4: Production Infrastructure Readiness."""
from __future__ import annotations

import asyncio
from pathlib import Path
import re
from types import SimpleNamespace
from uuid import uuid4

from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings, get_uvicorn_proxy_kwargs, validate_startup_security
from app.core.exceptions import APIError
from app.database import get_db
from app.main import create_app
from app.services.rate_limit import (
    RateLimiter,
    RedisRateLimitBackend,
    enforce_mfa_rate_limit,
    enforce_register_rate_limit,
    enforce_submission_rate_limit,
    reset_rate_limiter_state,
    set_rate_limiter,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _prod_settings(**overrides) -> Settings:
    data = {
        "database_url": "postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
        "app_env": "production",
        "debug": False,
        "jwt_secret_key": "prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
        "mfa_encryption_key": Fernet.generate_key().decode("ascii"),
        "supabase_url": "https://prodproj.supabase.co",
        "supabase_service_role_key": "sb-secret-prod-service-role-key-1234567890",
        "cors_origins": ["https://animewall.example"],
        "rate_limit_enabled": True,
        "rate_limit_backend": "redis",
        "rate_limit_redis_url": "rediss://:RedisProdSecret99@redis.internal:6379/0",
        "https_enabled": True,
        "hsts_max_age_seconds": 31536000,
        "trusted_proxy_hosts": ["127.0.0.1/32"],
    }
    data.update(overrides)
    return Settings(**data)


class _SharedFakeRedisClient:
    """Thread/async-safe atomic Lua fixed-window store shared across simulated app workers."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._counters: dict[str, int] = {}
        self.down = False

    async def eval(self, _script: str, _numkeys: int, key: str, window_ms: int):
        if self.down:
            raise RedisConnectionError("Simulated Redis outage")
        async with self._lock:
            current = self._counters.get(key, 0) + 1
            self._counters[key] = current
            return [current, int(window_ms)]

    async def ping(self) -> bool:
        if self.down:
            raise RedisConnectionError("Simulated Redis outage")
        return True

    async def aclose(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _restore_rate_limiter():
    yield
    reset_rate_limiter_state()


@pytest.mark.parametrize("app_env", ["production", "staging"])
def test_prod_and_staging_require_valid_non_placeholder_redis_and_mfa_startup_security(app_env: str):
    cfg = _prod_settings(app_env=app_env)
    validate_startup_security(cfg)

    with pytest.raises(ValidationError, match="RATE_LIMIT_ENABLED"):
        _prod_settings(app_env=app_env, rate_limit_enabled=False)

    with pytest.raises(ValidationError, match="RATE_LIMIT_BACKEND"):
        _prod_settings(app_env=app_env, rate_limit_backend="memory")

    with pytest.raises(ValidationError, match="RATE_LIMIT_FAIL_CLOSED"):
        _prod_settings(app_env=app_env, rate_limit_fail_closed=False)

    with pytest.raises(ValidationError, match="RATE_LIMIT_REDIS_URL"):
        _prod_settings(app_env=app_env, rate_limit_redis_url=None)

    placeholder_url = "rediss://:YOUR_REDIS_PASSWORD@YOUR_REDIS_HOST:6379/0"
    with pytest.raises(ValidationError) as placeholder_err:
        _prod_settings(app_env=app_env, rate_limit_redis_url=placeholder_url)
    assert "RATE_LIMIT_REDIS_URL" in str(placeholder_err.value)
    assert "YOUR_REDIS_PASSWORD" not in str(placeholder_err.value)

    cfg_mutated = _prod_settings(app_env=app_env)
    cfg_mutated.rate_limit_redis_url = SecretStr(placeholder_url)
    with pytest.raises(ValueError, match="RATE_LIMIT_REDIS_URL"):
        validate_startup_security(cfg_mutated)

    # CORS cannot allow wildcards, localhost, or HTTP in production
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        _prod_settings(app_env=app_env, cors_origins=["*"])
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        _prod_settings(app_env=app_env, cors_origins=["https://localhost:3000"])
    if app_env == "production":
        with pytest.raises(ValidationError, match="https://"):
            _prod_settings(app_env="production", cors_origins=["http://animewall.example"])

    # Trusted proxy alignment with Uvicorn flags
    assert get_uvicorn_proxy_kwargs(cfg) == {
        "proxy_headers": True,
        "forwarded_allow_ips": "127.0.0.1/32",
    }
    assert get_uvicorn_proxy_kwargs(_prod_settings(trusted_proxy_hosts=[])) == {"proxy_headers": False}


@pytest.mark.asyncio
async def test_multi_worker_shared_redis_counters_across_two_independent_workers():
    shared_redis = _SharedFakeRedisClient()
    worker_settings = _prod_settings(
        rate_limit_login_ip_limit=4,
        rate_limit_login_account_limit=10,
        rate_limit_register_ip_limit=3,
        rate_limit_mfa_ip_limit=10,
        rate_limit_mfa_user_limit=3,
        rate_limit_submission_user_limit=2,
        rate_limit_submission_ip_limit=10,
    )

    # Two independent FastAPI app instances with completely separate RateLimiter objects
    # (no shared in-memory state), connected only via the shared Redis store.
    worker_1 = create_app(worker_settings)
    worker_2 = create_app(worker_settings)
    limiter_w1 = RateLimiter(app_settings=worker_settings, redis_backend=RedisRateLimitBackend(client=shared_redis))
    limiter_w2 = RateLimiter(app_settings=worker_settings, redis_backend=RedisRateLimitBackend(client=shared_redis))

    async def _call_on_worker(worker_app, limiter, method, path, *, json_body=None, client_ip="198.51.100.10"):
        set_rate_limiter(limiter)
        async with AsyncClient(
            transport=ASGITransport(app=worker_app, client=("127.0.0.1", 80)),
            base_url="https://api.animewall.example",
        ) as client:
            return await client.request(
                method,
                path,
                json=json_body,
                headers={"X-Forwarded-For": client_ip, "X-Forwarded-Proto": "https"},
            )

    class _EmptyAuthDB:
        async def execute(self, _stmt):
            return SimpleNamespace(scalar_one_or_none=lambda: None)

        async def scalar(self, _stmt):
            return None

    async def _db_override():
        yield _EmptyAuthDB()

    for app_inst in (worker_1, worker_2):
        app_inst.dependency_overrides[get_db] = _db_override

    try:
        # 1. Login quota (limit=4 per IP) split 2 on Worker 1 + 2 on Worker 2 -> 5th on Worker 2 returns 429
        for i in range(4):
            w_app, w_lim = (worker_1, limiter_w1) if i % 2 == 0 else (worker_2, limiter_w2)
            res = await _call_on_worker(
                w_app,
                w_lim,
                "POST",
                "/api/auth/login",
                json_body={"email": f"u{i}@example.com", "password": "WrongPassword123!"},
            )
            assert res.status_code == 401
        blocked_login = await _call_on_worker(
            worker_2,
            limiter_w2,
            "POST",
            "/api/auth/login",
            json_body={"email": "u4@example.com", "password": "WrongPassword123!"},
        )
        assert blocked_login.status_code == 429
        assert blocked_login.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
        assert "Retry-After" in blocked_login.headers

        # 2. Registration quota (limit=3 per IP) enforced across Worker 1 and Worker 2
        fake_req = SimpleNamespace(
            client=SimpleNamespace(host="127.0.0.1"),
            headers=SimpleNamespace(getlist=lambda _h: ["198.51.100.20"]),
        )
        for idx in range(3):
            set_rate_limiter(limiter_w1 if idx % 2 == 0 else limiter_w2)
            await enforce_register_rate_limit(fake_req)  # type: ignore[arg-type]
        set_rate_limiter(limiter_w2)
        with pytest.raises(APIError) as reg_blocked:
            await enforce_register_rate_limit(fake_req)  # type: ignore[arg-type]
        assert reg_blocked.value.status_code == 429

        # 3. MFA quota (limit=3 per user) shared across Worker 1 and Worker 2
        staff_id = uuid4()
        for idx in range(3):
            set_rate_limiter(limiter_w1 if idx == 0 else limiter_w2)
            await enforce_mfa_rate_limit(fake_req, staff_id)  # type: ignore[arg-type]
        set_rate_limiter(limiter_w1)
        with pytest.raises(APIError) as mfa_blocked:
            await enforce_mfa_rate_limit(fake_req, staff_id)  # type: ignore[arg-type]
        assert mfa_blocked.value.status_code == 429

        # 4. Submission quota (limit=2 per user) shared across Worker 1 and Worker 2
        set_rate_limiter(limiter_w1)
        await enforce_submission_rate_limit(fake_req, staff_id)  # type: ignore[arg-type]
        set_rate_limiter(limiter_w2)
        await enforce_submission_rate_limit(fake_req, staff_id)  # type: ignore[arg-type]
        set_rate_limiter(limiter_w1)
        with pytest.raises(APIError) as sub_blocked:
            await enforce_submission_rate_limit(fake_req, staff_id)  # type: ignore[arg-type]
        assert sub_blocked.value.status_code == 429
    finally:
        worker_1.dependency_overrides.clear()
        worker_2.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_redis_outage_fails_closed_without_memory_fallback_or_secret_leaks():
    shared_redis = _SharedFakeRedisClient()
    shared_redis.down = True
    prod_cfg = _prod_settings()
    prod_app = create_app(prod_cfg)
    limiter = RateLimiter(app_settings=prod_cfg, redis_backend=RedisRateLimitBackend(client=shared_redis))
    set_rate_limiter(limiter)

    class _HealthyDB:
        async def execute(self, _stmt):
            return SimpleNamespace(scalar_one_or_none=lambda: None)

    async def _db_override():
        yield _HealthyDB()

    prod_app.dependency_overrides[get_db] = _db_override
    try:
        async with AsyncClient(
            transport=ASGITransport(app=prod_app, client=("127.0.0.1", 80)),
            base_url="https://api.animewall.example",
        ) as client:
            # Login fails closed with 503 when Redis is unreachable (never falls back to memory)
            login_res = await client.post(
                "/api/auth/login",
                json={"email": "staff@example.com", "password": "Password123!"},
                headers={"X-Forwarded-Proto": "https"},
            )
            assert login_res.status_code == 503
            body = login_res.json()
            assert body["error"]["code"] == "RATE_LIMIT_STORAGE_UNAVAILABLE"
            assert "RedisProdSecret99" not in login_res.text

            # /api/health/ready reports 503 DEPENDENCY_UNAVAILABLE with rate_limit='unavailable'
            ready_res = await client.get("/api/health/ready", headers={"X-Forwarded-Proto": "https"})
            assert ready_res.status_code == 503
            ready_body = ready_res.json()
            assert ready_body["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
            assert ready_body["error"]["details"]["dependencies"]["rate_limit"] == "unavailable"
            assert "RedisProdSecret99" not in ready_res.text

            # When Redis recovers, readiness returns 200 connected
            shared_redis.down = False
            ok_ready = await client.get("/api/health/ready", headers={"X-Forwarded-Proto": "https"})
            assert ok_ready.status_code == 200
            assert ok_ready.json()["data"]["dependencies"]["rate_limit"] == "connected"
    finally:
        prod_app.dependency_overrides.clear()


def test_production_frontend_configuration_has_no_localhost_fallback():
    api_js = (REPO_ROOT / "js" / "api.js").read_text(encoding="utf-8")
    config_js = (REPO_ROOT / "js" / "config.js").read_text(encoding="utf-8")
    config_example = (REPO_ROOT / "js" / "config.example.js").read_text(encoding="utf-8")
    index_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")

    # Localhost fallback applies ONLY in non-production; production returns configError + null apiBaseUrl
    assert "if (isProduction)" in api_js
    assert "Production API configuration error: ANIMEWALL_API_BASE_URL is missing." in api_js
    assert "Production ANIMEWALL_API_BASE_URL must use https://." in api_js
    assert "Production ANIMEWALL_API_BASE_URL cannot point to localhost or loopback hosts." in api_js

    # Runtime config files must not contain hardcoded localhost URLs
    assert "127.0.0.1" not in config_example
    assert "localhost" not in config_example.lower()
    assert "window.ANIMEWALL_ENV = 'production';" in config_example
    assert not re.search(r"apiBaseUrl\s*[:=]\s*['\"]https?://(?:127\.0\.0\.1|localhost)", config_js, re.IGNORECASE)
    assert '<meta name="animewall-api-base-url" content="">' in index_html
    assert index_html.index("js/config.js") < index_html.index("js/api.js")

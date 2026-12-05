"""Regression tests for P0.2 startup/proxy hardening and P0.3 production security safeguards."""
from __future__ import annotations

from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
import pytest

from app.core.config import Settings, get_uvicorn_proxy_kwargs, validate_startup_security
from app.main import create_app
from app.services.rate_limit import RateLimiter, RateLimitRule, resolve_client_ip


def _valid_prod_kwargs(**overrides) -> dict:
    data = {
        "database_url": "postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
        "app_env": "production",
        "debug": False,
        "jwt_secret_key": "prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
        "mfa_encryption_key": Fernet.generate_key().decode("ascii"),
        "cors_origins": ["https://animewall.example"],
        "rate_limit_enabled": True,
        "rate_limit_backend": "redis",
        "rate_limit_redis_url": "redis://redis.internal:6379/0",
        "supabase_url": "https://prodproj.supabase.co",
        "supabase_service_role_key": "sb-secret-prod-service-role-key-1234567890",
        "https_enabled": True,
        "trusted_proxy_hosts": ["10.0.0.0/8"],
    }
    data.update(overrides)
    return data


@pytest.mark.parametrize("env", ["production", "staging"])
def test_prod_and_staging_reject_memory_rate_limit_and_disabled_fail_closed(env):
    with pytest.raises(ValidationError, match="memory"):
        Settings(**_valid_prod_kwargs(app_env=env, rate_limit_backend="memory"))

    with pytest.raises(ValidationError, match="RATE_LIMIT_FAIL_CLOSED"):
        Settings(**_valid_prod_kwargs(app_env=env, rate_limit_fail_closed=False))

    with pytest.raises(ValidationError, match="RATE_LIMIT_ENABLED"):
        Settings(**_valid_prod_kwargs(app_env=env, rate_limit_enabled=False))

    with pytest.raises(ValidationError, match="RATE_LIMIT_REDIS_URL"):
        Settings(**_valid_prod_kwargs(app_env=env, rate_limit_backend="auto", rate_limit_redis_url=None))


def test_uvicorn_proxy_kwargs_align_with_trusted_proxy_hosts():
    no_proxy_settings = Settings(**_valid_prod_kwargs(trusted_proxy_hosts=[]))
    assert get_uvicorn_proxy_kwargs(no_proxy_settings) == {"proxy_headers": False}

    proxy_settings = Settings(**_valid_prod_kwargs(trusted_proxy_hosts="10.0.0.0/8, 127.0.0.1/32"))
    assert get_uvicorn_proxy_kwargs(proxy_settings) == {
        "proxy_headers": True,
        "forwarded_allow_ips": "10.0.0.0/8,127.0.0.1/32",
    }


def test_arbitrary_forwarded_ip_headers_cannot_bypass_rate_limits():
    from fastapi import Request

    spoofed_headers = [
        (b"x-forwarded-for", b"198.51.100.10"),
        (b"x-real-ip", b"198.51.100.11"),
        (b"forwarded", b"for=198.51.100.12;proto=https"),
        (b"true-client-ip", b"198.51.100.13"),
        (b"cf-connecting-ip", b"198.51.100.14"),
    ]
    req = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/auth/login",
            "headers": spoofed_headers,
            "client": ("203.0.113.55", 4444),
        }
    )
    assert resolve_client_ip(req, trusted_proxy_hosts=[]) == "203.0.113.55"
    assert resolve_client_ip(req, trusted_proxy_hosts=["10.0.0.0/8"]) == "203.0.113.55"

    # Even when peer IS a trusted proxy, non-XFF spoof headers are ignored and right-to-left XFF is enforced.
    proxied_req = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/auth/login",
            "headers": [
                (b"x-forwarded-for", b"1.1.1.1, 203.0.113.88, 10.0.0.5"),
                (b"x-real-ip", b"198.51.100.99"),
                (b"cf-connecting-ip", b"198.51.100.77"),
            ],
            "client": ("10.0.0.2", 443),
        }
    )
    assert resolve_client_ip(proxied_req, trusted_proxy_hosts=["10.0.0.0/8"]) == "203.0.113.88"


def test_jwt_secret_and_cors_validation_in_production():
    # Too short (< 32 chars)
    with pytest.raises(ValidationError, match="32 characters"):
        Settings(**_valid_prod_kwargs(jwt_secret_key="too-short-secret"))

    # Placeholder rejected in production
    with pytest.raises(ValidationError, match="placeholder"):
        Settings(
            **_valid_prod_kwargs(
                jwt_secret_key="REPLACE_WITH_A_RANDOM_SECRET_AT_LEAST_32_CHARACTERS_LONG"
            )
        )

    # Low entropy rejected in production
    with pytest.raises(ValidationError, match="diversity"):
        Settings(**_valid_prod_kwargs(jwt_secret_key="a" * 40))

    # Startup validator rejects missing JWT secret even in dev startup
    dev_missing_jwt = Settings(
        database_url="postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
        app_env="development",
        jwt_secret_key=None,
    )
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        validate_startup_security(dev_missing_jwt)

    # Wildcard, empty, localhost, and http:// CORS validation in production
    with pytest.raises(ValidationError, match="wildcard"):
        Settings(**_valid_prod_kwargs(cors_origins=["*"]))
    with pytest.raises(ValidationError, match="at least one"):
        Settings(**_valid_prod_kwargs(cors_origins=[]))
    with pytest.raises(ValidationError, match="localhost"):
        Settings(**_valid_prod_kwargs(cors_origins=["https://localhost:5500"]))
    with pytest.raises(ValidationError, match="https://"):
        Settings(**_valid_prod_kwargs(cors_origins=["http://animewall.example"]))
    with pytest.raises(ValidationError, match="DEBUG"):
        Settings(**_valid_prod_kwargs(debug=True))


@pytest.mark.asyncio
async def test_production_disables_swagger_redoc_and_openapi_docs():
    prod_settings = Settings(**_valid_prod_kwargs())
    prod_app = create_app(prod_settings)

    async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="https://api.animewall.example") as client:
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/redoc")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404

        root_res = await client.get("/")
        assert root_res.status_code == 200
        assert "docs" not in root_res.json()["data"]


@pytest.mark.asyncio
async def test_security_headers_and_conditional_hsts_behavior():
    # 1. Production with HTTPS_ENABLED=True + genuine HTTPS -> emits HSTS and full security headers
    prod_https_app = create_app(Settings(**_valid_prod_kwargs(https_enabled=True, trusted_proxy_hosts=["10.0.0.0/8"])))
    async with AsyncClient(transport=ASGITransport(app=prod_https_app, client=("203.0.113.10", 443)), base_url="https://api.animewall.example") as client:
        res = await client.get("/api/health/live")
        assert res.status_code == 200
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-frame-options"] == "DENY"
        assert res.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert res.headers["cross-origin-opener-policy"] == "same-origin"
        assert res.headers["x-permitted-cross-domain-policies"] == "none"
        assert "default-src 'none'" in res.headers["content-security-policy"]
        assert res.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"

        # Auth paths add Cache-Control: no-store automatically
        auth_401 = await client.get("/api/auth/me")
        assert auth_401.headers["cache-control"] == "no-store"

    # 2. Trusted proxy terminating TLS with X-Forwarded-Proto: https -> emits HSTS
    async with AsyncClient(transport=ASGITransport(app=prod_https_app, client=("10.0.0.2", 80)), base_url="http://api.animewall.example") as client:
        proxied_https = await client.get("/api/health/live", headers={"X-Forwarded-Proto": "https"})
        assert proxied_https.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"

    # 3. Untrusted peer spoofing X-Forwarded-Proto: https over plain HTTP -> NO HSTS!
    async with AsyncClient(transport=ASGITransport(app=prod_https_app, client=("203.0.113.10", 80)), base_url="http://api.animewall.example") as client:
        spoofed_http = await client.get("/api/health/live", headers={"X-Forwarded-Proto": "https"})
        assert "strict-transport-security" not in spoofed_http.headers

    # 4. Production with HTTPS_ENABLED=False -> NO HSTS even on https scheme
    prod_no_https_app = create_app(Settings(**_valid_prod_kwargs(https_enabled=False)))
    async with AsyncClient(transport=ASGITransport(app=prod_no_https_app), base_url="https://api.animewall.example") as client:
        no_hsts = await client.get("/api/health/live")
        assert "strict-transport-security" not in no_hsts.headers

    # 5. Development / test env -> security headers present, HSTS absent
    dev_app = create_app(
        Settings(
            database_url="postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
            app_env="development",
            jwt_secret_key="dev-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
            https_enabled=True,
        )
    )
    async with AsyncClient(transport=ASGITransport(app=dev_app), base_url="https://localhost") as client:
        dev_res = await client.get("/api/health/live")
        assert dev_res.headers["x-content-type-options"] == "nosniff"
        assert "strict-transport-security" not in dev_res.headers


def test_secret_errors_do_not_expose_secret_values():
    secret_password = "super-sensitive-redis-pass-xyz"
    with pytest.raises(ValidationError) as exc_info:
        Settings(**_valid_prod_kwargs(rate_limit_redis_url=f"http://user:{secret_password}@badscheme:6379/0"))
    assert secret_password not in str(exc_info.value)

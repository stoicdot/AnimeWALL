"""Regression tests for P0.4: Production API, Supabase, CORS, Proxy, and Nginx Config."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
import pytest

from app.core.config import Settings
from app.database import get_db
from app.main import create_app
from app.services.tokens import create_access_token

REPO_ROOT = Path(__file__).resolve().parents[2]


def _prod_settings_kwargs(**overrides) -> dict:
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
        "rate_limit_redis_url": "rediss://:redis-pass@redis.internal:6379/0",
        "https_enabled": True,
        "hsts_max_age_seconds": 31536000,
        "trusted_proxy_hosts": ["127.0.0.1/32"],
    }
    data.update(overrides)
    return data


def test_production_env_validation_checks_supabase_hsts_and_secrets():
    # Missing or placeholder Supabase URL / service-role key rejected without echoing secrets
    with pytest.raises(ValidationError, match="SUPABASE_URL"):
        Settings(**_prod_settings_kwargs(supabase_url=None))

    with pytest.raises(ValidationError, match="https://"):
        Settings(**_prod_settings_kwargs(supabase_url="http://prodproj.supabase.co"))

    with pytest.raises(ValidationError, match="placeholder"):
        Settings(**_prod_settings_kwargs(supabase_url="https://YOUR_PROJECT.supabase.co"))

    with pytest.raises(ValidationError, match="SUPABASE_SERVICE_ROLE_KEY"):
        Settings(**_prod_settings_kwargs(supabase_service_role_key=None))

    secret_placeholder = "YOUR_SERVER_ONLY_SERVICE_ROLE_KEY_SECRET"
    with pytest.raises(ValidationError, match="placeholder"):
        Settings(**_prod_settings_kwargs(supabase_service_role_key=secret_placeholder))

    leaked_key = "sb-secret-leak-check-1234567890"
    with pytest.raises(ValidationError) as short_hsts_err:
        Settings(**_prod_settings_kwargs(supabase_service_role_key=leaked_key, hsts_max_age_seconds=0, https_enabled=True))
    assert leaked_key not in str(short_hsts_err.value)
    assert "HSTS_MAX_AGE_SECONDS" in str(short_hsts_err.value)


@pytest.mark.asyncio
async def test_production_cors_preflight_credentials_and_authorization_headers():
    prod_settings = Settings(**_prod_settings_kwargs())
    prod_app = create_app(prod_settings)

    user_id = uuid4()
    fake_user = SimpleNamespace(
        id=user_id,
        username="prod_user",
        email="prod@example.com",
        role="user",
        token_version=0,
        is_active=True,
    )

    class _UserDB:
        async def execute(self, _stmt):
            return SimpleNamespace(scalar_one_or_none=lambda: fake_user)

        async def scalar(self, _stmt):
            return fake_user

    async def _db_override():
        yield _UserDB()

    prod_app.dependency_overrides[get_db] = _db_override

    try:
        async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="https://api.animewall.example") as client:
            # Allowed HTTPS origin preflight with Authorization header
            preflight_ok = await client.options(
                "/api/auth/me",
                headers={
                    "Origin": "https://animewall.example",
                    "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "Authorization, Content-Type",
                },
            )
            assert preflight_ok.status_code == 200
            assert preflight_ok.headers["access-control-allow-origin"] == "https://animewall.example"
            assert preflight_ok.headers["access-control-allow-credentials"] == "true"
            allowed_headers = preflight_ok.headers["access-control-allow-headers"].lower()
            assert "authorization" in allowed_headers
            assert "content-type" in allowed_headers

            # Disallowed origin preflight receives no allow-origin header
            preflight_bad = await client.options(
                "/api/auth/me",
                headers={
                    "Origin": "https://evil.example",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert "access-control-allow-origin" not in preflight_bad.headers

            # Authenticated GET honors Authorization + exact Origin + security headers
            token = create_access_token(subject=user_id, token_version=0)
            authed = await client.get(
                "/api/auth/me",
                headers={
                    "Origin": "https://animewall.example",
                    "Authorization": f"Bearer {token}",
                },
            )
            assert authed.status_code == 200
            assert authed.headers["access-control-allow-origin"] == "https://animewall.example"
            assert authed.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
            assert authed.headers["cache-control"] == "no-store"
            assert authed.headers["x-content-type-options"] == "nosniff"
    finally:
        prod_app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_reverse_proxy_forwarded_proto_and_production_headers():
    prod_settings = Settings(**_prod_settings_kwargs(trusted_proxy_hosts=["10.0.0.0/8"]))
    prod_app = create_app(prod_settings)

    # Behind trusted Nginx proxy terminating TLS -> HSTS and security headers present
    async with AsyncClient(transport=ASGITransport(app=prod_app, client=("10.0.0.4", 80)), base_url="http://api.animewall.example") as client:
        res = await client.get("/api/health/live", headers={"X-Forwarded-Proto": "https"})
        assert res.status_code == 200
        assert res.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
        assert res.headers["x-frame-options"] == "DENY"
        assert "default-src 'none'" in res.headers["content-security-policy"]

    # Plain HTTP direct or untrusted X-Forwarded-Proto -> no HSTS header
    async with AsyncClient(transport=ASGITransport(app=prod_app, client=("203.0.113.5", 80)), base_url="http://api.animewall.example") as client:
        res_untrusted = await client.get("/api/health/live", headers={"X-Forwarded-Proto": "https"})
        assert res_untrusted.status_code == 200
        assert "strict-transport-security" not in res_untrusted.headers


def _resolve_nginx_config(repo_root: Path) -> str:
    nginx_dir = repo_root / "deploy" / "nginx"
    raw = (nginx_dir / "animewall.conf.template").read_text(encoding="utf-8")
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("include snippets/") and stripped.endswith(";"):
            rel_path = stripped[len("include ") : -1].strip()
            snippet_text = (nginx_dir / rel_path).read_text(encoding="utf-8")
            raw += "\n" + snippet_text
    # Resolve nested includes one more level (e.g. frontend-headers -> security-headers)
    for snippet in (nginx_dir / "snippets").glob("*.conf"):
        raw += "\n" + snippet.read_text(encoding="utf-8")
    return raw


def test_nginx_template_and_frontend_config_wiring():
    nginx_conf = _resolve_nginx_config(REPO_ROOT)
    assert "return 301 https://$host$request_uri;" in nginx_conf
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in nginx_conf
    assert "client_max_body_size 18m;" in nginx_conf
    assert "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;" in nginx_conf
    assert "proxy_set_header X-Forwarded-Proto $scheme;" in nginx_conf
    assert "limit_req_zone" in nginx_conf
    assert 'add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;' in nginx_conf
    assert "location = /js/config.js" in nginx_conf

    config_js = (REPO_ROOT / "js" / "config.js").read_text(encoding="utf-8")
    assert "127.0.0.1:8000" not in config_js

    index_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
    assert '<meta name="animewall-api-base-url"' in index_html
    assert index_html.index("js/config.js") < index_html.index("js/api.js")

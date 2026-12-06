"""Regression tests for Milestone 7.1: Fail-fast MFA_ENCRYPTION_KEY startup validation."""
from __future__ import annotations

import asyncio

from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError
import pytest

from app.core.config import (
    Settings,
    validate_mfa_encryption_key_for_env,
    validate_startup_security,
)
from app.main import create_app


def _base_prod_like_kwargs(*, app_env: str = "production", **overrides) -> dict:
    data = {
        "database_url": "postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
        "app_env": app_env,
        "debug": False,
        "jwt_secret_key": "prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
        "mfa_encryption_key": Fernet.generate_key().decode("ascii"),
        "cors_origins": ["https://animewall.example"],
        "rate_limit_enabled": True,
        "rate_limit_backend": "redis",
        "rate_limit_redis_url": "rediss://:redis-pass@redis.internal:6379/0",
        "supabase_url": "https://prodproj.supabase.co",
        "supabase_service_role_key": "sb-secret-prod-service-role-key-1234567890",
        "https_enabled": True,
        "hsts_max_age_seconds": 31536000,
    }
    data.update(overrides)
    return data


@pytest.mark.parametrize("app_env", ["production", "staging"])
@pytest.mark.parametrize("missing_key", [None, "", "   "])
def test_prod_and_staging_reject_missing_mfa_encryption_key(app_env: str, missing_key: str | None):
    kwargs = _base_prod_like_kwargs(app_env=app_env, mfa_encryption_key=missing_key)
    with pytest.raises(ValidationError, match="MFA_ENCRYPTION_KEY"):
        Settings(**kwargs)

    constructed = Settings(**_base_prod_like_kwargs(app_env=app_env))
    constructed.mfa_encryption_key = SecretStr(missing_key) if missing_key is not None else None

    with pytest.raises(ValueError, match="MFA_ENCRYPTION_KEY"):
        constructed.validate_security_posture()

    with pytest.raises(ValueError, match="MFA_ENCRYPTION_KEY"):
        validate_startup_security(constructed)


@pytest.mark.parametrize("app_env", ["production", "staging"])
@pytest.mark.parametrize(
    "bad_key",
    [
        "not-a-valid-fernet-key-9999",
        "change-me-fernet-secret-value-0001",
        "placeholder-mfa-encryption-key-0002",
        "short-key",
    ],
)
def test_prod_and_staging_reject_malformed_or_placeholder_mfa_key_without_leaking(
    app_env: str,
    bad_key: str,
    caplog: pytest.LogCaptureFixture,
):
    with caplog.at_level("DEBUG"):
        with pytest.raises(ValidationError) as exc_info:
            Settings(**_base_prod_like_kwargs(app_env=app_env, mfa_encryption_key=bad_key))

    assert "MFA_ENCRYPTION_KEY" in str(exc_info.value)
    assert bad_key not in str(exc_info.value)
    assert bad_key not in caplog.text

    constructed = Settings(**_base_prod_like_kwargs(app_env=app_env))
    constructed.mfa_encryption_key = SecretStr(bad_key)

    with caplog.at_level("DEBUG"):
        with pytest.raises(ValueError) as startup_exc:
            validate_startup_security(constructed)

    assert "MFA_ENCRYPTION_KEY" in str(startup_exc.value)
    assert bad_key not in str(startup_exc.value)
    assert bad_key not in caplog.text


@pytest.mark.parametrize("app_env", ["production", "staging"])
def test_prod_and_staging_accept_valid_fernet_key_and_reject_post_init_tampering(
    app_env: str,
    caplog: pytest.LogCaptureFixture,
):
    valid_key = Fernet.generate_key().decode("ascii")
    cfg = Settings(**_base_prod_like_kwargs(app_env=app_env, mfa_encryption_key=valid_key))

    with caplog.at_level("DEBUG"):
        cfg.validate_security_posture()
        validate_startup_security(cfg)
        validate_mfa_encryption_key_for_env(cfg.mfa_encryption_key, app_env=app_env)
        application = create_app(cfg)

        async def _enter_lifespan() -> None:
            async with application.router.lifespan_context(application):
                pass

        asyncio.run(_enter_lifespan())

    assert valid_key not in caplog.text

    # Simulate settings mutation or stale object before FastAPI lifespan executes.
    cfg.mfa_encryption_key = None
    with pytest.raises(ValueError, match="MFA_ENCRYPTION_KEY"):
        async def _fail_lifespan() -> None:
            async with application.router.lifespan_context(application):
                pass

        asyncio.run(_fail_lifespan())


def test_development_and_test_preserve_optional_mfa_encryption_key():
    for env_name in ("development", "test"):
        cfg = Settings(
            database_url="postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
            app_env=env_name,
            jwt_secret_key="dev-only-secret-key-at-least-32-chars-long-1234",
            mfa_encryption_key=None,
        )
        cfg.validate_security_posture()
        validate_startup_security(cfg)

        bad_dev_key = "malformed-dev-fernet-key"
        with pytest.raises(ValidationError) as exc_info:
            Settings(
                database_url="postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
                app_env=env_name,
                jwt_secret_key="dev-only-secret-key-at-least-32-chars-long-1234",
                mfa_encryption_key=bad_dev_key,
            )
        assert bad_dev_key not in str(exc_info.value)

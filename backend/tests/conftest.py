"""Test configuration; the test database URL is never used for real queries."""
import os

import pytest

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://test_user:test_password@127.0.0.1:5432/test_animewall",
)
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-only-secret-key-32-chars-minimum-123456789")
os.environ.setdefault("CORS_ORIGINS", '["http://localhost"]')


@pytest.fixture(autouse=True)
def _reset_rate_limiter_between_tests():
    """Keep process-local rate-limit counters isolated across unit tests."""
    from app.core.config import settings
    from app.services.rate_limit import RateLimiter, set_rate_limiter

    set_rate_limiter(RateLimiter(app_settings=settings))
    yield
    set_rate_limiter(RateLimiter(app_settings=settings))

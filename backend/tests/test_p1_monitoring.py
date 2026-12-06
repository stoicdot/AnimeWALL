"""Regression tests for P1.3: Structured Logging, Request Tracking, Health, and Error Monitoring."""
from __future__ import annotations

from io import StringIO
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError

from app.core.config import Settings, settings
from app.core.logging import configure_logging, redact_log_text, sanitize_request_id
from app.core.monitoring import (
    MonitoringEvent,
    capture_operational_error,
    reset_error_reporter,
    set_error_reporter,
)
from app.database import get_db
from app.dependencies import get_current_user
from app.main import create_app
from app.scripts import backup_database, verify_restore
from app.services.db_backup import BackupExecutionError, BackupIntegrityError
from app.services.rate_limit import RateLimiter, RateLimitRule, RedisRateLimitBackend, set_rate_limiter
from app.services.storage import StorageError, upload_image


class _RecordingReporter:
    def __init__(self) -> None:
        self.events: list[MonitoringEvent] = []

    def report(self, event: MonitoringEvent) -> None:
        self.events.append(event)


@pytest.fixture(autouse=True)
def _restore_logging_and_reporter():
    yield
    reset_error_reporter()
    configure_logging(settings)


def _prod_settings(**overrides) -> Settings:
    data = {
        "database_url": "postgresql+asyncpg://test_user:SuperSecretDbPass99@127.0.0.1:5432/test_animewall",
        "app_env": "production",
        "debug": False,
        "jwt_secret_key": "prod-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
        "mfa_encryption_key": Fernet.generate_key().decode("ascii"),
        "supabase_url": "https://prodproj.supabase.co",
        "supabase_service_role_key": "sb-secret-prod-service-role-key-1234567890",
        "cors_origins": ["https://animewall.example"],
        "rate_limit_enabled": True,
        "rate_limit_backend": "redis",
        "rate_limit_redis_url": "rediss://:RedisSecret999@redis.internal:6379/0",
        "https_enabled": True,
        "trusted_proxy_hosts": ["10.0.0.0/8"],
    }
    data.update(overrides)
    return Settings(**data)


@pytest.mark.asyncio
async def test_production_json_logging_and_no_duplicate_handlers():
    stream = StringIO()
    prod = _prod_settings()
    prod_app = create_app(prod)
    # Reconfigure twice to confirm idempotency (zero duplicate handlers or duplicate lines)
    configure_logging(prod, stream=stream)
    configure_logging(prod, stream=stream)

    managed = [h for h in logging.getLogger().handlers if getattr(h, "_animewall_managed", False)]
    assert len(managed) == 1

    async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="https://api.animewall.example") as client:
        resp = await client.get("/api/health/live")
        assert resp.status_code == 200
        req_id = resp.headers["x-request-id"]
        UUID(req_id)

    lines = [line for line in stream.getvalue().splitlines() if line.strip()]
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["level"] == "INFO"
    assert parsed["event"] == "http.request"
    assert parsed["request_id"] == req_id
    assert parsed["method"] == "GET"
    assert parsed["path"] == "/api/health/live"
    assert parsed["status_code"] == 200
    assert isinstance(parsed["duration_ms"], (int, float))
    assert parsed["timestamp"].endswith("Z")


@pytest.mark.asyncio
async def test_development_human_readable_logging():
    stream = StringIO()
    dev = Settings(
        database_url="postgresql+asyncpg://u:p@127.0.0.1:5432/db",
        app_env="development",
        jwt_secret_key="dev-9xK#m2!pQ7zL@4vN8wR6yT1bC5fH0jD3",
    )
    dev_app = create_app(dev)
    configure_logging(dev, stream=stream)

    async with AsyncClient(transport=ASGITransport(app=dev_app), base_url="http://localhost") as client:
        resp = await client.get("/api/health/live")
        assert resp.status_code == 200
        req_id = resp.headers["x-request-id"]

    output = stream.getvalue().strip()
    assert f"[req={req_id}]" in output
    assert "http.request" in output
    assert "GET /api/health/live -> 200" in output
    with pytest.raises(json.JSONDecodeError):
        json.loads(output)


@pytest.mark.asyncio
async def test_request_id_propagation_on_500_and_injection_protection():
    stream = StringIO()
    prod = _prod_settings()
    prod_app = create_app(prod)
    configure_logging(prod, stream=stream)

    @prod_app.get("/__boom_test")
    async def _boom():
        raise RuntimeError("boom postgresql://u:RawDbPass@db.internal:5432/animewall")

    recorder = _RecordingReporter()
    set_error_reporter(recorder)

    forged_header = "evil-id\r\n{\"forged\":true}"
    assert sanitize_request_id(forged_header) is None

    async with AsyncClient(
        transport=ASGITransport(app=prod_app, raise_app_exceptions=False),
        base_url="https://api.animewall.example",
    ) as client:
        resp = await client.get(
            "/__boom_test?token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sig",
            headers={"X-Request-ID": forged_header, "Authorization": "Bearer secret-jwt-token-abc"},
        )

    assert resp.status_code == 500
    header_rid = resp.headers.get("x-request-id")
    assert header_rid is not None
    UUID(header_rid)
    assert resp.json()["error"]["request_id"] == header_rid
    assert "RawDbPass" not in resp.text

    log_lines = [line for line in stream.getvalue().splitlines() if line.strip()]
    assert all("RawDbPass" not in line and "forged" not in line and "secret-jwt-token-abc" not in line for line in log_lines)
    parsed_logs = [json.loads(line) for line in log_lines]
    assert all(entry["request_id"] == header_rid for entry in parsed_logs)
    events = {entry["event"]: entry for entry in parsed_logs}
    assert "http.unhandled_5xx" in events
    assert events["http.unhandled_5xx"]["exception_class"] == "RuntimeError"
    assert events["http.request"]["status_code"] == 500
    assert "?" not in events["http.request"]["path"]

    assert any(ev.event == "http.unhandled_5xx" and ev.request_id == header_rid for ev in recorder.events)


def test_sensitive_data_redaction():
    fake_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signaturepart"
    raw = (
        f"Authorization: Bearer {fake_jwt} "
        "password=MyPassword123! "
        "postgresql+asyncpg://admin:DbPass987@db.example:5432/prod "
        "rediss://:RedisPass654@redis.example:6379/0 "
        "user=alice@example.com\nFAKE_LOG_INJECTION"
    )
    scrubbed = redact_log_text(raw)
    assert "\n" not in scrubbed and "\r" not in scrubbed
    assert "MyPassword123!" not in scrubbed
    assert "DbPass987" not in scrubbed
    assert "RedisPass654" not in scrubbed
    assert fake_jwt not in scrubbed
    assert "alice@example.com" not in scrubbed
    assert "[REDACTED_DB_URL]" in scrubbed
    assert "[REDACTED_REDIS_URL]" in scrubbed
    assert "[REDACTED_EMAIL]" in scrubbed
    assert "Bearer ***" in scrubbed


@pytest.mark.asyncio
async def test_health_readiness_captures_db_and_redis_failures_without_leaking_secrets():
    recorder = _RecordingReporter()
    set_error_reporter(recorder)

    prod = _prod_settings()
    prod_app = create_app(prod)

    class _BadDB:
        async def execute(self, _stmt):
            raise OperationalError("SELECT 1", {}, Exception("postgresql://u:DbSecret@127.0.0.1/db unreachable"))

    async def _bad_db_override():
        yield _BadDB()

    prod_app.dependency_overrides[get_db] = _bad_db_override

    try:
        async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="https://api.animewall.example") as client:
            live = await client.get("/api/health/live")
            assert live.status_code == 200
            assert live.json()["data"]["status"] == "alive"

            unready_db = await client.get("/api/health/ready")
            assert unready_db.status_code == 503
            assert unready_db.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
            assert "DbSecret" not in unready_db.text
            assert unready_db.headers.get("x-request-id") == unready_db.json()["error"]["request_id"]
    finally:
        prod_app.dependency_overrides.clear()

    assert any(ev.event == "db.connection_failed" and ev.exception_class == "OperationalError" for ev in recorder.events)

    # DB ok, Redis readiness ping fails -> 503 DEPENDENCY_UNAVAILABLE + rate_limit.redis_failed
    recorder.events.clear()

    class _OkDB:
        async def execute(self, _stmt):
            return 1

    async def _ok_db_override():
        yield _OkDB()

    failing_redis = AsyncMock()
    failing_redis.ping = AsyncMock(side_effect=RedisConnectionError("RedisSecret999 refused"))
    set_rate_limiter(
        RateLimiter(app_settings=prod, redis_backend=RedisRateLimitBackend(client=failing_redis))
    )
    prod_app.dependency_overrides[get_db] = _ok_db_override

    try:
        async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="https://api.animewall.example") as client:
            unready_redis = await client.get("/api/health/ready")
            assert unready_redis.status_code == 503
            assert unready_redis.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
            assert unready_redis.json()["error"]["details"]["dependencies"]["rate_limit"] == "unavailable"
            assert "RedisSecret999" not in unready_redis.text
    finally:
        prod_app.dependency_overrides.clear()

    assert any(ev.event == "rate_limit.redis_failed" and ev.exception_class == "ConnectionError" for ev in recorder.events)


@pytest.mark.asyncio
async def test_redis_supabase_image_and_backup_failures_emit_monitoring_events():
    recorder = _RecordingReporter()
    set_error_reporter(recorder)

    # 1. Redis failure during rate limit enforcement
    prod = _prod_settings()
    failing_redis = AsyncMock()
    failing_redis.eval = AsyncMock(side_effect=RedisConnectionError("rediss://:Pass@host:6379 down"))
    limiter = RateLimiter(app_settings=prod, redis_backend=RedisRateLimitBackend(client=failing_redis))
    with pytest.raises(Exception):
        await limiter.enforce((RateLimitRule(scope="auth_login", key_kind="ip", identifier="1.2.3.4", limit=5, window_seconds=60),))
    assert any(ev.event == "rate_limit.redis_failed" and "Pass" not in ev.message for ev in recorder.events)

    # 2. Supabase Storage error
    recorder.events.clear()
    mock_client = MagicMock()
    mock_client.storage.from_.side_effect = RuntimeError("supabase service_role_key=sb_secret_xyz")
    with patch("app.services.storage.get_storage_client", return_value=mock_client):
        with pytest.raises(StorageError):
            await upload_image(file_bytes=b"abc", object_path="u/w/original.webp", content_type="image/webp", bucket="wallpaper-submissions")
    assert any(ev.event == "storage.supabase_failed" and ev.exception_class == "RuntimeError" for ev in recorder.events)

    # 3. Image processing failure on submission endpoint
    recorder.events.clear()
    dev_app = create_app()
    user = SimpleNamespace(id=uuid4(), username="u1", role="user", is_active=True)

    class _NoQueryDB:
        async def scalar(self, _stmt):
            return None

    async def _db():
        yield _NoQueryDB()

    dev_app.dependency_overrides[get_db] = _db
    dev_app.dependency_overrides[get_current_user] = lambda: user
    try:
        async with AsyncClient(transport=ASGITransport(app=dev_app), base_url="http://localhost") as client:
            bad_img = await client.post(
                "/api/submissions",
                data={"title": "Test", "anime_name": "Test", "license_name": "Orig"},
                files={"file": ("bad.png", b"not-a-valid-image", "image/png")},
            )
            assert bad_img.status_code == 422
    finally:
        dev_app.dependency_overrides.clear()
    assert any(ev.event == "image.processing_failed" for ev in recorder.events)

    # 4. Background backup and restore CLI failures emit events cleanly
    recorder.events.clear()
    with patch("app.scripts.backup_database.create_verified_backup", side_effect=BackupExecutionError("pg_dump failed")):
        assert backup_database.main([]) == 1
    with patch("app.scripts.verify_restore.find_latest_backup", side_effect=BackupIntegrityError("missing")):
        assert verify_restore.main([]) == 1
    assert any(ev.event == "backup.execution_failed" for ev in recorder.events)
    assert any(ev.event == "backup.restore_failed" for ev in recorder.events)

    # 5. Faulty external error reporter never breaks application code
    class _BrokenReporter:
        def report(self, _event: MonitoringEvent) -> None:
            raise RuntimeError("Webhook sink unreachable")

    set_error_reporter(_BrokenReporter())
    ev = capture_operational_error("http.test", "safe handling check")
    assert ev.event == "http.test"

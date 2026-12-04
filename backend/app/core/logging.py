"""Structured JSON/text logging with request ID context and secret redaction."""
from __future__ import annotations

from contextvars import ContextVar, Token
from datetime import datetime, timezone
import json
import logging
import re
import sys
from typing import Any

from app.core.config import Settings, settings

_request_id_var: ContextVar[str | None] = ContextVar("animewall_request_id", default=None)

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]*\b")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
_CONN_URL_RE = re.compile(r"(?i)\b(postgres(?:ql)?(?:\+[a-z0-9_]+)?|rediss?)://[^\s\"'<>]+")
_KV_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|pgpassword|token|access_token|refresh_token|csrf_token|"
    r"x-csrf-token|aw_access|aw_refresh|aw_csrf|otp|otp_code|totp|recovery_code|recovery_codes|"
    r"mfa_secret|mfa_token|challenge_token|otpauth_uri|secret|jwt_secret_key|mfa_encryption_key|"
    r"service_role_key|supabase_service_role_key|x-api-key|api_key|apikey)\s*([=:])\s*([^\s,;\"']+)"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def get_current_request_id() -> str | None:
    """Return the active request ID bound to the current async execution context."""
    return _request_id_var.get()


def set_current_request_id(request_id: str | None) -> Token[str | None]:
    """Bind a sanitized request ID to the current async context."""
    return _request_id_var.set(sanitize_request_id(request_id))


def reset_current_request_id(token: Token[str | None]) -> None:
    """Restore the previous request ID context token."""
    _request_id_var.reset(token)


def sanitize_request_id(value: str | None) -> str | None:
    """Prevent CRLF or log injection via request IDs."""
    if value is None:
        return None
    stripped = _CONTROL_CHARS_RE.sub("", str(value).strip())
    if not stripped or not _SAFE_REQUEST_ID_RE.fullmatch(stripped):
        return None
    return stripped


def sanitize_log_path(path: str | None) -> str:
    """Normalize HTTP path for logging without query strings or control chars."""
    raw = str(path or "/").split("?", 1)[0]
    cleaned = _CONTROL_CHARS_RE.sub("", raw)
    return cleaned[:200] or "/"


def _configured_secret_values(app_settings: Settings | None = None) -> tuple[str, ...]:
    active = app_settings or settings
    secrets: list[str] = []
    for attr in (
        "jwt_secret_key",
        "mfa_encryption_key",
        "supabase_service_role_key",
        "rate_limit_redis_url",
        "rate_limit_key_salt",
        "database_restore_test_url",
        "monitoring_webhook_url",
    ):
        val = getattr(active, attr, None)
        if val is not None:
            raw = val.get_secret_value().strip()
            if raw:
                secrets.append(raw)
    if getattr(active, "database_url", None):
        secrets.append(str(active.database_url).strip())
    return tuple(secrets)


def redact_log_text(value: Any, *, app_settings: Settings | None = None) -> str:
    """Scrub secrets, tokens, DB/Redis URLs, PII emails, and control characters."""
    text = _CONTROL_CHARS_RE.sub(" ", str(value if value is not None else ""))
    for secret in _configured_secret_values(app_settings):
        if secret and secret in text:
            text = text.replace(secret, "[REDACTED_SECRET]")

    text = _CONN_URL_RE.sub(
        lambda m: "[REDACTED_REDIS_URL]" if m.group(1).lower().startswith("redis") else "[REDACTED_DB_URL]",
        text,
    )
    text = _BEARER_RE.sub("Bearer ***", text)
    text = _JWT_RE.sub("[REDACTED_JWT]", text)
    text = _KV_SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
    text = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    return text.strip()


def sanitize_log_dict(
    data: dict[str, Any] | None,
    *,
    app_settings: Settings | None = None,
) -> dict[str, Any]:
    """Recursively sanitize structured dictionary values without logging secrets."""
    if not data:
        return {}
    sensitive_keys = {
        "password",
        "passwd",
        "token",
        "access_token",
        "refresh_token",
        "jwt",
        "authorization",
        "secret",
        "mfa_secret",
        "mfa_token",
        "challenge_token",
        "otp",
        "otp_code",
        "totp",
        "otpauth_uri",
        "recovery_code",
        "recovery_codes",
        "mfa_encryption_key",
        "service_role_key",
        "database_url",
        "redis_url",
        "email",
        "file_bytes",
    }
    sanitized: dict[str, Any] = {}
    for key, value in data.items():
        clean_key = _CONTROL_CHARS_RE.sub("", str(key))
        if clean_key.lower() in sensitive_keys:
            sanitized[clean_key] = "***"
        elif isinstance(value, dict):
            sanitized[clean_key] = sanitize_log_dict(value, app_settings=app_settings)
        elif isinstance(value, (int, float, bool)) or value is None:
            sanitized[clean_key] = value
        else:
            sanitized[clean_key] = redact_log_text(value, app_settings=app_settings)
    return sanitized


class RequestContextFilter(logging.Filter):
    """Attach sanitized request_id and default event name to every log record."""

    def __init__(self, app_settings: Settings | None = None) -> None:
        super().__init__()
        self._settings = app_settings or settings

    def filter(self, record: logging.LogRecord) -> bool:
        explicit_rid = getattr(record, "request_id", None)
        resolved_rid = sanitize_request_id(explicit_rid) or get_current_request_id() or "system"
        record.request_id = resolved_rid

        explicit_event = getattr(record, "event", None)
        if explicit_event:
            record.event = _CONTROL_CHARS_RE.sub("", str(explicit_event))
        else:
            record.event = record.name

        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.safe_message = redact_log_text(rendered, app_settings=self._settings)

        exc_class = getattr(record, "exception_class", None)
        if not exc_class and record.exc_info and record.exc_info[0] is not None:
            exc_class = record.exc_info[0].__name__
        record.exception_class = _CONTROL_CHARS_RE.sub("", str(exc_class)) if exc_class else None

        err_msg = getattr(record, "error_message", None)
        if not err_msg and record.exc_info and record.exc_info[1] is not None:
            err_msg = str(record.exc_info[1])
        record.safe_error_message = (
            redact_log_text(err_msg, app_settings=self._settings)[:300]
            if err_msg
            else None
        )
        return True


class JsonLogFormatter(logging.Formatter):
    """Single-line JSON log formatter for production and staging."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(record.msecs):03d}Z"
        payload: dict[str, Any] = {
            "timestamp": ts,
            "level": record.levelname,
            "event": getattr(record, "event", record.name),
            "logger": record.name,
            "request_id": getattr(record, "request_id", "system"),
            "message": getattr(record, "safe_message", redact_log_text(record.getMessage())),
        }
        for field in ("method", "path", "status_code", "duration_ms"):
            val = getattr(record, field, None)
            if val is not None:
                payload[field] = val
        exc_class = getattr(record, "exception_class", None)
        if exc_class:
            payload["exception_class"] = exc_class
        safe_err = getattr(record, "safe_error_message", None)
        if safe_err:
            payload["error_message"] = safe_err
        extra_ctx = getattr(record, "context", None)
        if isinstance(extra_ctx, dict) and extra_ctx:
            payload["context"] = sanitize_log_dict(extra_ctx)
        return json.dumps(payload, ensure_ascii=False)


class DevTextLogFormatter(logging.Formatter):
    """Concise, human-readable formatter for development and test runs."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rid = getattr(record, "request_id", "system")
        event = getattr(record, "event", record.name)
        msg = getattr(record, "safe_message", redact_log_text(record.getMessage()))
        parts = [f"{ts} {record.levelname:<7} [req={rid}] {event}: {msg}"]
        method = getattr(record, "method", None)
        path = getattr(record, "path", None)
        status_code = getattr(record, "status_code", None)
        duration_ms = getattr(record, "duration_ms", None)
        if method and path and status_code is not None:
            parts.append(f"({method} {path} -> {status_code} in {duration_ms}ms)")
        exc_class = getattr(record, "exception_class", None)
        if exc_class:
            parts.append(f"exc={exc_class}")
        return " ".join(parts)


def build_log_formatter(app_settings: Settings | None = None) -> logging.Formatter:
    """Instantiate the configured JSON or human-readable formatter."""
    active = app_settings or settings
    return JsonLogFormatter() if active.effective_log_format == "json" else DevTextLogFormatter()


def configure_logging(app_settings: Settings | None = None, *, stream: Any = None) -> logging.Logger:
    """Configure application logging idempotently with zero duplicate handlers."""
    active = app_settings or settings
    level = getattr(logging, active.log_level, logging.INFO)

    root_logger = logging.getLogger()
    root_logger.handlers = [
        h for h in root_logger.handlers
        if not (type(h) is logging.StreamHandler or getattr(h, "_animewall_managed", False))
    ]

    handler = logging.StreamHandler(stream or sys.stdout)
    handler._animewall_managed = True  # type: ignore[attr-defined]
    handler.setLevel(level)
    handler.setFormatter(build_log_formatter(active))
    handler.addFilter(RequestContextFilter(active))
    root_logger.addHandler(handler)
    if root_logger.level == logging.NOTSET or root_logger.level > level:
        root_logger.setLevel(level)

    app_logger = logging.getLogger("app")
    app_logger.handlers.clear()
    app_logger.setLevel(level)
    app_logger.propagate = True

    logging.getLogger("uvicorn.error").setLevel(level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    return app_logger

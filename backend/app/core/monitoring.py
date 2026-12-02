"""Provider-neutral error monitoring and operational alerting interfaces."""
from __future__ import annotations

from dataclasses import dataclass, field
import logging
from typing import Any, Literal, Protocol

from app.core.config import settings
from app.core.logging import (
    get_current_request_id,
    redact_log_text,
    sanitize_log_dict,
    sanitize_request_id,
)

Severity = Literal["warning", "error", "critical"]


@dataclass(frozen=True, slots=True)
class MonitoringEvent:
    """Sanitized error/alert payload emitted across operational failure domains."""

    event: str
    severity: Severity
    message: str
    request_id: str
    exception_class: str | None = None
    context: dict[str, Any] = field(default_factory=dict)


class ErrorReporter(Protocol):
    """Abstract interface for external error-monitoring or alert sinks."""

    def report(self, event: MonitoringEvent) -> None:
        """Record or dispatch a sanitized operational event."""


class StructuredLogReporter:
    """Default zero-cost reporter forwarding structured operational events to logging."""

    def __init__(self, logger_name: str = "app.monitoring") -> None:
        self._logger = logging.getLogger(logger_name)

    def report(self, event: MonitoringEvent) -> None:
        level = logging.CRITICAL if event.severity == "critical" else (
            logging.WARNING if event.severity == "warning" else logging.ERROR
        )
        self._logger.log(
            level,
            event.message,
            extra={
                "event": event.event,
                "request_id": event.request_id,
                "exception_class": event.exception_class,
                "context": event.context,
            },
        )


_default_log_reporter = StructuredLogReporter()
_reporter: ErrorReporter | None = None


def get_error_reporter() -> ErrorReporter | None:
    """Return the active external ErrorReporter hook, if configured."""
    return _reporter


def set_error_reporter(reporter: ErrorReporter | None) -> None:
    """Register a provider-neutral external ErrorReporter hook (for alerts/tests)."""
    global _reporter
    _reporter = reporter


def reset_error_reporter() -> None:
    """Clear any custom external ErrorReporter hook."""
    set_error_reporter(None)


def capture_operational_error(
    event: str,
    message: str,
    *,
    severity: Severity = "error",
    exc: BaseException | None = None,
    request_id: str | None = None,
    context: dict[str, Any] | None = None,
) -> MonitoringEvent:
    """Sanitize, log structurally, and dispatch an operational failure event."""
    resolved_rid = sanitize_request_id(request_id) or get_current_request_id() or "system"
    exc_class = type(exc).__name__ if exc is not None else None
    safe_ctx = sanitize_log_dict(context or {})
    if settings.monitoring_webhook_url is not None:
        safe_ctx.setdefault("alert_webhook_configured", True)

    mon_event = MonitoringEvent(
        event=event,
        severity=severity,
        message=redact_log_text(message),
        request_id=resolved_rid,
        exception_class=exc_class,
        context=safe_ctx,
    )
    _default_log_reporter.report(mon_event)
    if _reporter is not None:
        try:
            _reporter.report(mon_event)
        except Exception:
            logging.getLogger(__name__).warning(
                "Monitoring reporter failed cleanly.",
                extra={"event": "monitoring.reporter_failed", "request_id": resolved_rid},
            )
    return mon_event

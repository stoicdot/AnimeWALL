"""Small ASGI middleware used across API requests."""
import logging
import time
from urllib.parse import unquote
from uuid import uuid4

from starlette.datastructures import MutableHeaders

from app.core.config import Settings, settings
from app.core.logging import reset_current_request_id, sanitize_log_path, set_current_request_id
from app.services.rate_limit import parse_trusted_proxy_networks

_request_logger = logging.getLogger("app.http")

_DOCS_PATHS = {"/docs", "/docs/oauth2-redirect", "/redoc"}
_SENSITIVE_PATH_PREFIXES = (
    "/auth",
    "/admin",
    "/submissions",
    "/favorites",
)


def _extract_request_scheme(scope, trusted_networks) -> str:
    """Determine effective request scheme without trusting spoofed X-Forwarded-Proto."""
    raw_scheme = str(scope.get("scheme") or "http").lower()
    if raw_scheme == "https":
        return "https"
    if not trusted_networks:
        return raw_scheme

    client = scope.get("client")
    peer_host = client[0] if client and len(client) >= 1 else ""
    if not peer_host:
        return raw_scheme

    import ipaddress

    try:
        peer_ip = ipaddress.ip_address(peer_host.split("%", 1)[0])
    except ValueError:
        return raw_scheme

    if not any(peer_ip in net for net in trusted_networks):
        return raw_scheme

    for header_name, header_value in scope.get("headers", ()):
        if header_name.lower() == b"x-forwarded-proto":
            proto = header_value.decode("latin1").split(",", 1)[0].strip().lower()
            if proto in {"http", "https"}:
                return proto
    return raw_scheme


def _is_sensitive_path(path: str, api_prefix: str) -> bool:
    normalized = unquote(path)
    prefix = api_prefix.rstrip("/")
    if prefix and normalized.startswith(prefix):
        normalized = normalized[len(prefix) :]
    return any(normalized == seg or normalized.startswith(f"{seg}/") for seg in _SENSITIVE_PATH_PREFIXES)


class SecurityHeadersMiddleware:
    """Attach standard HTTP security headers and conditional HSTS on verified HTTPS responses."""

    def __init__(self, app, app_settings: Settings | None = None):
        self.app = app
        self._settings = app_settings or settings
        self._trusted_networks = parse_trusted_proxy_networks(self._settings.trusted_proxy_hosts)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "/")
        effective_scheme = _extract_request_scheme(scope, self._trusted_networks)
        has_auth_header = any(name.lower() == b"authorization" for name, _ in scope.get("headers", ()))
        is_sensitive = has_auth_header or _is_sensitive_path(path, self._settings.api_prefix)

        csp = (
            "frame-ancestors 'none'; base-uri 'self'"
            if (self._settings.expose_api_docs and path in _DOCS_PATHS)
            else "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )

        async def send_with_security_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
                headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
                headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
                headers.setdefault("Content-Security-Policy", csp)

                if is_sensitive:
                    headers.setdefault("Cache-Control", "no-store")

                if (
                    self._settings.https_enabled
                    and self._settings.is_production_like
                    and effective_scheme == "https"
                ):
                    hsts_parts = [f"max-age={self._settings.hsts_max_age_seconds}"]
                    if self._settings.hsts_include_subdomains:
                        hsts_parts.append("includeSubDomains")
                    if self._settings.hsts_preload:
                        hsts_parts.append("preload")
                    headers.setdefault("Strict-Transport-Security", "; ".join(hsts_parts))

            await send(message)

        await self.app(scope, receive, send_with_security_headers)


class RequestIDMiddleware:
    """Attach a server-generated request ID to state/context/headers and log HTTP telemetry."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        token = set_current_request_id(request_id)
        start = time.perf_counter()
        status_code = 500
        method = str(scope.get("method") or "GET").upper()
        safe_path = sanitize_log_path(scope.get("path"))

        async def send_with_request_id(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 200))
                headers = MutableHeaders(scope=message)
                headers["x-request-id"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            logged_path = safe_path
            level = logging.ERROR if status_code >= 500 else logging.INFO
            _request_logger.log(
                level,
                "HTTP request processed",
                extra={
                    "event": "http.request",
                    "request_id": request_id,
                    "method": method,
                    "path": logged_path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )
            reset_current_request_id(token)

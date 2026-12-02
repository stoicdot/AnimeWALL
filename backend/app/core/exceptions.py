"""Consistent API error responses without leaking internal exception details."""
from http import HTTPStatus
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_current_request_id, sanitize_log_path, sanitize_request_id
from app.core.monitoring import capture_operational_error


class APIError(Exception):
    """An intentional, safe-to-display application error."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def _resolve_request_id(request: Request) -> str | None:
    return (
        sanitize_request_id(getattr(request.state, "request_id", None))
        or get_current_request_id()
    )


def _with_request_id_header(request: Request, headers: dict[str, str] | None = None) -> dict[str, str]:
    merged = dict(headers) if headers else {}
    request_id = _resolve_request_id(request)
    if request_id and not any(k.lower() == "x-request-id" for k in merged):
        merged["X-Request-ID"] = request_id
    return merged


def error_body(
    request: Request,
    code: str,
    message: str,
    details: Any = None,
) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": _resolve_request_id(request),
        }
    }


async def api_error_handler(request: Request, exc: APIError) -> JSONResponse:
    if exc.status_code >= 500:
        capture_operational_error(
            "http.api_5xx",
            f"API returned 5xx status ({exc.code}).",
            severity="error",
            exc=exc,
            request_id=_resolve_request_id(request),
            context={
                "method": request.method,
                "path": sanitize_log_path(request.url.path),
                "status_code": exc.status_code,
                "code": exc.code,
            },
        )
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(request, exc.code, exc.message, exc.details),
        headers=_with_request_id_header(request, exc.headers),
    )


async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    try:
        message = HTTPStatus(exc.status_code).phrase
    except ValueError:
        message = "Request failed."
    code = f"HTTP_{exc.status_code}"
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(request, code, message),
        headers=_with_request_id_header(request, dict(exc.headers) if exc.headers else None),
    )


async def validation_error_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    # Exclude Pydantic's `input` and `ctx` values to avoid echoing submitted secrets.
    details = [
        {
            "field": ".".join(str(part) for part in item.get("loc", ())),
            "message": item.get("msg", "Invalid value."),
            "code": item.get("type", "validation_error"),
        }
        for item in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=error_body(
            request,
            "VALIDATION_ERROR",
            "One or more fields are invalid.",
            details,
        ),
        headers=_with_request_id_header(request),
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = _resolve_request_id(request) or "unknown"
    capture_operational_error(
        "http.unhandled_5xx",
        "Unhandled server exception during HTTP request.",
        severity="critical",
        exc=exc,
        request_id=request_id,
        context={
            "method": request.method,
            "path": sanitize_log_path(request.url.path),
            "status_code": 500,
        },
    )
    return JSONResponse(
        status_code=500,
        content=error_body(
            request,
            "INTERNAL_SERVER_ERROR",
            "An unexpected server error occurred.",
        ),
        headers=_with_request_id_header(request),
    )

"""AnimeWall FastAPI application entry point."""
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, settings, validate_startup_security
from app.core.exceptions import (
    APIError, api_error_handler, http_error_handler,
    unhandled_error_handler, validation_error_handler,
)
from app.core.middleware import RequestIDMiddleware, SecurityHeadersMiddleware
from app.database import dispose_database
from app.routers.admin import router as admin_router
from app.routers.auth import router as auth_router
from app.routers.categories import router as categories_router
from app.routers.collections import router as collections_router
from app.routers.favorites import router as favorites_router
from app.routers.health import router as health_router
from app.routers.newsletter import router as newsletter_router
from app.routers.submissions import router as submissions_router
from app.routers.wallpapers import router as wallpapers_router
from app.services.rate_limit import dispose_rate_limiter

logging.basicConfig(level=getattr(logging, settings.log_level), format="%(asctime)s %(levelname)s %(name)s %(message)s")


def create_app(app_settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application with environment security safeguards."""
    active_settings = app_settings or settings

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        """Validate startup security configuration and release pooled resources on shutdown."""
        validate_startup_security(active_settings)
        yield
        await dispose_rate_limiter()
        await dispose_database()

    docs_url = "/docs" if active_settings.expose_api_docs else None
    redoc_url = "/redoc" if active_settings.expose_api_docs else None
    openapi_url = "/openapi.json" if active_settings.expose_api_docs else None

    application = FastAPI(
        title=active_settings.app_name,
        version=active_settings.app_version,
        description="Backend API for AnimeWall — Find Your Anime Aesthetic.",
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=lifespan,
    )
    application.add_exception_handler(APIError, api_error_handler)
    application.add_exception_handler(StarletteHTTPException, http_error_handler)
    application.add_exception_handler(RequestValidationError, validation_error_handler)
    application.add_exception_handler(Exception, unhandled_error_handler)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(active_settings.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"],
    )
    application.add_middleware(SecurityHeadersMiddleware, app_settings=active_settings)
    application.add_middleware(RequestIDMiddleware)

    for route in (
        health_router, categories_router, auth_router, wallpapers_router,
        collections_router, favorites_router, submissions_router,
        newsletter_router, admin_router,
    ):
        application.include_router(route, prefix=active_settings.api_prefix)

    @application.get("/", tags=["System"], include_in_schema=False)
    async def root() -> dict[str, object]:
        data: dict[str, object] = {
            "service": active_settings.app_name,
            "version": active_settings.app_version,
            "health": f"{active_settings.api_prefix}/health/live",
        }
        if docs_url is not None:
            data["docs"] = docs_url
        return {"data": data}

    return application


app = create_app()

"""AnimeWall FastAPI application entry point."""
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import settings
from app.core.exceptions import (
    APIError, api_error_handler, http_error_handler,
    unhandled_error_handler, validation_error_handler,
)
from app.core.middleware import RequestIDMiddleware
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

logging.basicConfig(level=getattr(logging, settings.log_level), format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Release pooled DB connections when Uvicorn shuts down."""
    yield
    await dispose_database()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Backend API for AnimeWall — Find Your Anime Aesthetic.",
    docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json",
    lifespan=lifespan,
)
app.add_exception_handler(APIError, api_error_handler)
app.add_exception_handler(StarletteHTTPException, http_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(Exception, unhandled_error_handler)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)
app.add_middleware(RequestIDMiddleware)

for route in (
    health_router, categories_router, auth_router, wallpapers_router,
    collections_router, favorites_router, submissions_router,
    newsletter_router, admin_router,
):
    app.include_router(route, prefix=settings.api_prefix)


@app.get("/", tags=["System"], include_in_schema=False)
async def root() -> dict[str, object]:
    return {"data": {"service": settings.app_name, "version": settings.app_version, "docs": "/docs", "health": f"{settings.api_prefix}/health/live"}}

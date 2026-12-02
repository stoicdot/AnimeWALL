"""Liveness and readiness endpoints for local development and deployment checks."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import error_body
from app.core.monitoring import capture_operational_error
from app.database import get_db
from app.services.rate_limit import get_rate_limiter

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("/live", summary="Check whether the API process is alive")
async def liveness() -> dict[str, object]:
    """Liveness checks process health without touching external dependencies."""
    return {
        "data": {
            "status": "alive",
            "service": settings.app_name,
            "version": settings.app_version,
            "environment": settings.app_env,
        }
    }


@router.get("/ready", summary="Check whether the API can reach critical dependencies")
async def readiness(
    request: Request,
    session: AsyncSession = Depends(get_db),
):
    """Verify PostgreSQL connectivity and active rate-limit Redis readiness safely."""
    request_id = getattr(request.state, "request_id", "unknown")
    dependencies: dict[str, str] = {
        "database": "connected",
        "storage": (
            "configured"
            if (settings.supabase_url and settings.supabase_service_role_key)
            else "unconfigured"
        ),
    }

    try:
        await session.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        dependencies["database"] = "unavailable"
        capture_operational_error(
            "db.connection_failed",
            "Database readiness check failed.",
            severity="error",
            exc=exc,
            request_id=request_id,
        )
        return JSONResponse(
            status_code=503,
            content=error_body(
                request,
                "DATABASE_UNAVAILABLE",
                "The service is temporarily unavailable.",
                {"dependencies": dependencies},
            ),
            headers={"X-Request-ID": str(request_id)} if request_id != "unknown" else None,
        )

    rate_limit_status = await get_rate_limiter().check_readiness(request_id=request_id)
    dependencies["rate_limit"] = rate_limit_status
    if rate_limit_status == "unavailable":
        return JSONResponse(
            status_code=503,
            content=error_body(
                request,
                "DEPENDENCY_UNAVAILABLE",
                "The service is temporarily unavailable.",
                {"dependencies": dependencies},
            ),
            headers={"X-Request-ID": str(request_id)} if request_id != "unknown" else None,
        )

    return {
        "data": {
            "status": "ready",
            "database": "connected",
            "service": settings.app_name,
            "dependencies": dependencies,
        }
    }

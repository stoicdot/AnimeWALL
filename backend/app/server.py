"""Uvicorn entry point with proxy-header settings aligned to TRUSTED_PROXY_HOSTS."""
from __future__ import annotations

import os
import uvicorn

from app.core.config import get_uvicorn_proxy_kwargs, settings, validate_startup_security


def main() -> None:
    """Validate startup security posture and start Uvicorn safely."""
    validate_startup_security(settings)
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    workers = int(os.getenv("WEB_CONCURRENCY", "1"))
    proxy_kwargs = get_uvicorn_proxy_kwargs(settings)
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        workers=workers,
        **proxy_kwargs,
    )


if __name__ == "__main__":
    main()

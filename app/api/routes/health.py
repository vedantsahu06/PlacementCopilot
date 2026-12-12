from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db.mongo import ping_mongo

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe. Must never perform external I/O."""

    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": "0.1.0",
        "environment": settings.environment,
    }


@router.get("/ready")
async def ready(request: Request, deep: bool = Query(default=False)) -> JSONResponse:
    """Readiness probe.

    Shallow mode reports configuration only. ``?deep=true`` also pings MongoDB,
    which is useful locally and in deployment smoke checks but too slow for
    Render's health checks.
    """

    settings = get_settings()
    checks: dict[str, str] = {
        "mongodb": "configured" if settings.has_mongo else "not_configured",
        "chroma": "configured" if settings.has_chroma else "not_configured",
        "gemini": "configured" if settings.has_gemini else "not_configured",
        "live_jobs": "configured" if settings.has_live_jobs else "not_configured",
    }

    store = getattr(request.app.state, "workspace_store", None)
    storage = getattr(store, "backend", "uninitialized")
    persistent = bool(getattr(store, "persistent", False))

    if deep and settings.has_mongo:
        checks["mongodb"] = "ok" if await ping_mongo() else "error"

    failed = [name for name, status in checks.items() if status == "error"]
    status = "ok" if not failed else "degraded"

    return JSONResponse(
        status_code=503 if failed else 200,
        content={
            "status": status,
            "ready": not failed,
            "checks": checks,
            "storage": storage,
            "persistent": persistent,
            "version": "0.1.0",
        },
    )

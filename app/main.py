from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import health
from app.config import configure_tracing, get_settings
from app.db.mongo import close_mongo

logger = logging.getLogger(__name__)

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    configure_tracing()
    logger.info(
        "Starting %s (env=%s, mongo=%s, chroma=%s, gemini=%s)",
        settings.app_name,
        settings.environment,
        settings.has_mongo,
        settings.has_chroma,
        settings.has_gemini,
    )
    yield
    await close_mongo()


def create_app() -> FastAPI:
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="AI career intelligence agent built with FastAPI and LangGraph.",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Render health check stays at /health. The React app uses /api/*.
    application.include_router(health.router, include_in_schema=False)
    application.include_router(health.router, prefix="/api", tags=["system"])

    if WEB_DIST.is_dir():
        assets = WEB_DIST / "assets"
        if assets.is_dir():
            application.mount("/assets", StaticFiles(directory=assets), name="assets")

        @application.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str) -> FileResponse:
            candidate = (WEB_DIST / full_path).resolve()
            if candidate.is_file() and WEB_DIST in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(WEB_DIST / "index.html")
    else:

        @application.get("/", include_in_schema=False)
        async def api_only_root() -> HTMLResponse:
            return HTMLResponse(
                "<h1>Placement Copilot API</h1>"
                "<p>The React build was not found. See <a href='/docs'>/docs</a> "
                "or run the web dev server.</p>"
            )

    return application


app = create_app()

from __future__ import annotations

import logging
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api.errors import register_error_handlers
from app.api.limits import RequestLimitsMiddleware
from app.api.routes import (
    auth,
    autopilot,
    career,
    copilot,
    health,
    jobs,
    ops,
    progress,
    resumes,
    roles,
    scoring,
)
from app.config import Settings, configure_tracing, get_settings
from app.copilot.runtime import build_copilot_runtime
from app.db.mongo import close_mongo
from app.intelligence.generation.llm import GeminiStructuredLLM
from app.observability import RequestContextMiddleware, configure_logging
from app.services.auth import (
    MemoryRefreshStore,
    MemoryUserStore,
    MongoRefreshStore,
    MongoUserStore,
    RefreshStore,
    TokenService,
    UserStore,
)
from app.services.live_jobs import (
    LiveJobService,
    LiveJobStore,
    MemoryLiveJobStore,
    MongoLiveJobStore,
    configure_live_jobs,
)
from app.services.memory import open_user_memory
from app.services.rate_limit import MemoryRateLimiter, MongoRateLimiter, RateLimiter
from app.services.storage import build_workspace_store

logger = logging.getLogger(__name__)

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"


@asynccontextmanager
async def lifespan(application: FastAPI):
    settings = get_settings()
    problems = settings.production_problems()
    if problems:
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))
    configure_tracing()
    store = await build_workspace_store(settings)
    application.state.workspace_store = store
    mongo = store.backend == "mongo"
    users: UserStore = MongoUserStore.from_db() if mongo else MemoryUserStore()
    await users.initialize()
    application.state.users = users
    application.state.tokens = TokenService.from_settings(settings)
    refresh_tokens: RefreshStore = MongoRefreshStore.from_db() if mongo else MemoryRefreshStore()
    await refresh_tokens.initialize()
    application.state.refresh_tokens = refresh_tokens
    limiter: RateLimiter = MongoRateLimiter.from_db() if mongo else MemoryRateLimiter()
    await limiter.initialize()
    application.state.rate_limiter = limiter
    live_store: LiveJobStore = (
        MongoLiveJobStore.from_db() if store.backend == "mongo" else MemoryLiveJobStore()
    )
    await live_store.initialize()
    configure_live_jobs(LiveJobService(settings, live_store))
    if settings.index_on_startup:
        await _ensure_jd_index(settings)
    llm = GeminiStructuredLLM() if settings.llm_enabled else None
    application.state.llm = llm
    memory_stack = ExitStack()
    memory = open_user_memory(settings, store.backend, memory_stack)
    application.state.memory = memory
    copilot_runtime = (
        build_copilot_runtime(settings, store, llm, memory=memory) if llm is not None else None
    )
    application.state.copilot = copilot_runtime
    logger.info(
        "Starting %s (env=%s, storage=%s, auth=%s, copilot=%s, chroma=%s, gemini=%s, live_jobs=%s)",
        settings.app_name,
        settings.environment,
        store.backend,
        settings.effective_auth_mode,
        settings.copilot_mode if copilot_runtime is not None else "disabled",
        settings.has_chroma,
        settings.has_gemini,
        settings.has_live_jobs,
    )
    try:
        yield
    finally:
        if copilot_runtime is not None:
            copilot_runtime.close()
        memory_stack.close()
        await store.close()
        await close_mongo()


async def _ensure_jd_index(settings: Settings) -> None:
    """Bring the corpus vectors in line with the corpus at startup.

    Incremental: unchanged postings are not re-embedded (only relabelled if the
    metadata format changed), so a restart with a persistent index costs no embedding
    calls. Failures are logged and retrieval falls back to lexical search.
    """

    if settings.retrieval_mode != "semantic" or not settings.has_chroma or not settings.has_gemini:
        return
    import asyncio

    from app.intelligence.jd.corpus import load_corpus
    from app.intelligence.jd.retrieval import sync_index
    from app.services.retrieval import get_embedder, get_jd_collection

    def run() -> None:
        report = sync_index(get_jd_collection(), load_corpus(), get_embedder())
        logger.info(
            "jd_index.startup_sync added=%s updated=%s unchanged=%s deleted=%s",
            report.added,
            report.updated,
            report.unchanged,
            report.deleted,
        )

    try:
        await asyncio.to_thread(run)
    except Exception:
        logger.exception("jd_index.startup_sync failed; lexical fallback will be used")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)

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
    application.include_router(auth.router, prefix="/api")
    application.include_router(resumes.router, prefix="/api")
    application.include_router(roles.router, prefix="/api")
    application.include_router(scoring.router, prefix="/api")
    application.include_router(career.router, prefix="/api")
    application.include_router(jobs.router, prefix="/api")
    application.include_router(autopilot.router, prefix="/api")
    application.include_router(copilot.router, prefix="/api")
    application.include_router(progress.router, prefix="/api")
    application.include_router(ops.router, prefix="/api")
    application.add_middleware(RequestLimitsMiddleware)
    # Outermost, so the request ID covers CORS, limits, and error handling too.
    application.add_middleware(RequestContextMiddleware)
    register_error_handlers(application)

    if WEB_DIST.is_dir():
        assets = WEB_DIST / "assets"
        if assets.is_dir():
            application.mount("/assets", StaticFiles(directory=assets), name="assets")

        @application.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str) -> FileResponse:
            if full_path == "api" or full_path.startswith("api/"):
                # An unknown API path is a JSON 404, not the web app's index page.
                raise HTTPException(status_code=404, detail="Not found.")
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

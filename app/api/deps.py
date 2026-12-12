"""Shared FastAPI dependencies: storage, identity, and abuse/cost limits."""

import logging
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.intelligence.generation.llm import StructuredLLM
from app.metrics import metrics
from app.services.auth import AuthContext, AuthError, RefreshStore, TokenService, UserStore
from app.services.memory import UserMemory
from app.services.rate_limit import RateLimiter
from app.services.storage import WorkspaceStore
from app.services.workspace import WorkspaceError

logger = logging.getLogger(__name__)


class RateLimitedError(WorkspaceError):
    status_code = 429
    code = "RATE_LIMITED"

    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def get_store(request: Request) -> WorkspaceStore:
    store = getattr(request.app.state, "workspace_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Workspace storage is not initialized.")
    return cast(WorkspaceStore, store)


# The Phase 1 routes used get_store; keep a descriptive alias for the workspace service.
get_workspace_store = get_store


def get_llm(request: Request) -> StructuredLLM:
    llm = getattr(request.app.state, "llm", None)
    if llm is None:
        raise HTTPException(
            status_code=503,
            detail="AI generation is not configured. Set GEMINI_API_KEY to enable it.",
        )
    return cast(StructuredLLM, llm)


_bearer = HTTPBearer(auto_error=False, description="Access token from /api/auth/login")


async def get_owner_id(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str | None:
    """The authenticated user's ID, or None for anonymous use when auth is optional.

    A token that is present but invalid is always rejected, even in optional mode,
    so a stale session never silently becomes anonymous.
    """

    tokens = cast(TokenService, request.app.state.tokens)
    if credentials is not None:
        try:
            user_id = tokens.verify(credentials.credentials)
        except AuthError:
            logger.info("auth.token_rejected path=%s", request.url.path)
            metrics.inc("auth_failures_total", reason="invalid_token")
            raise
        request.state.user_id = user_id
        return user_id
    if get_settings().effective_auth_mode == "required":
        raise AuthError("Sign in to continue.")
    return None


async def require_user(owner: Annotated[str | None, Depends(get_owner_id)]) -> str:
    if owner is None:
        raise AuthError("Sign in to continue.")
    return owner


def get_users(request: Request) -> UserStore:
    return cast(UserStore, request.app.state.users)


def get_tokens(request: Request) -> TokenService:
    return cast(TokenService, request.app.state.tokens)


def get_memory(request: Request) -> UserMemory:
    return cast(UserMemory, request.app.state.memory)


def get_rate_limiter(request: Request) -> RateLimiter:
    return cast(RateLimiter, request.app.state.rate_limiter)


def client_ip(request: Request) -> str:
    """The client address as uvicorn resolved it (``--proxy-headers`` behind Render)."""

    return request.client.host if request.client else "unknown"


def get_auth_context(request: Request) -> AuthContext:
    return AuthContext(
        users=get_users(request),
        tokens=get_tokens(request),
        refresh=cast(RefreshStore, request.app.state.refresh_tokens),
        limiter=get_rate_limiter(request),
        settings=get_settings(),
    )


async def llm_budget(
    request: Request,
    owner: Annotated[str | None, Depends(get_owner_id)],
) -> None:
    """Gate for endpoints that spend Gemini quota.

    Signed-in users get an hourly and a daily allowance; anonymous callers (only in
    optional-auth mode) share a smaller hourly allowance per IP. Every admitted request
    is logged as a usage event for cost tracking.
    """

    settings = get_settings()
    if not settings.rate_limit_enabled:
        return
    limiter = get_rate_limiter(request)
    route = request.scope.get("route")
    path = getattr(route, "path", request.url.path)
    if owner is None:
        key = f"ip:{client_ip(request)}"
        windows = [(settings.anonymous_llm_requests_per_hour, 3600, "llm_hour")]
    else:
        key = f"u:{owner}"
        windows = [
            (settings.llm_requests_per_hour, 3600, "llm_hour"),
            (settings.llm_requests_per_day, 86400, "llm_day"),
        ]
    for limit, window, bucket in windows:
        decision = await limiter.hit(bucket, key, limit, window)
        if not decision.allowed:
            logger.warning(
                "rate_limit.llm_blocked bucket=%s subject=%s path=%s",
                bucket,
                "user" if owner else "anonymous",
                path,
            )
            metrics.inc("rate_limited_total", bucket=bucket)
            message = (
                "You have used your AI allowance for now. Try again later."
                if owner
                else "Sign in to keep using AI features, or try again later."
            )
            raise RateLimitedError(message, decision.retry_after)
    logger.info("usage.llm_request user=%s path=%s", owner or "anonymous", path)
    metrics.inc("llm_requests_total", route=path)


LLMBudget = Depends(llm_budget)

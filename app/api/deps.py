"""Shared FastAPI dependencies."""

from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.graph.runtime import AgentRuntime
from app.intelligence.generation.llm import StructuredLLM
from app.services.auth import AuthError, TokenService, UserStore
from app.services.memory import UserMemory
from app.services.storage import WorkspaceStore


def get_store(request: Request) -> WorkspaceStore:
    store = getattr(request.app.state, "workspace_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Workspace storage is not initialized.")
    return cast(WorkspaceStore, store)


# The Phase 1 routes used get_store; keep a descriptive alias for the workspace service.
get_workspace_store = get_store


def get_agent_runtime(request: Request) -> AgentRuntime:
    runtime = getattr(request.app.state, "agent_runtime", None)
    if runtime is None:
        raise HTTPException(status_code=503, detail="Agent runtime is not initialized.")
    return cast(AgentRuntime, runtime)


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
    """The authenticated user's ID, or None for anonymous use when AUTH_MODE=optional.

    A token that is present but invalid is always rejected, even in optional mode,
    so a stale session never silently becomes anonymous.
    """

    tokens = cast(TokenService, request.app.state.tokens)
    if credentials is not None:
        user_id = tokens.verify(credentials.credentials)
        request.state.user_id = user_id
        return user_id
    if get_settings().auth_mode == "required":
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

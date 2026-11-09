"""Shared FastAPI dependencies."""

from typing import cast

from fastapi import HTTPException, Request

from app.services.storage import WorkspaceStore


def get_store(request: Request) -> WorkspaceStore:
    store = getattr(request.app.state, "workspace_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Workspace storage is not initialized.")
    return cast(WorkspaceStore, store)

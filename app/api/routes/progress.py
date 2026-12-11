"""Learning progress and saved preferences (long-term memory). Signed-in users only."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import Field

from app.api.deps import get_memory, get_workspace_store, require_user
from app.intelligence.taxonomy import load_taxonomy
from app.schemas.career import Roadmap
from app.schemas.common import NonEmptyStr, SchemaModel
from app.services import career
from app.services.career import CareerInputError
from app.services.memory import UserMemory, UserProfile
from app.services.storage import WorkspaceStore

router = APIRouter(tags=["progress"])

User = Annotated[str, Depends(require_user)]
Memory = Annotated[UserMemory, Depends(get_memory)]
Store = Annotated[WorkspaceStore, Depends(get_workspace_store)]


class ProgressUpdate(SchemaModel):
    skill_id: NonEmptyStr
    completed: bool = True


class RoadmapProgress(SchemaModel):
    roadmap_id: str
    total_items: int = Field(ge=0)
    completed_items: int = Field(ge=0)
    percent: float = Field(ge=0, le=100)
    next_skill_id: str | None = None
    remaining_skill_ids: list[str]


class ProgressResponse(SchemaModel):
    profile: UserProfile
    roadmap: RoadmapProgress | None = None


def _roadmap_progress(roadmap: Roadmap, completed: list[str]) -> RoadmapProgress:
    done = set(completed)
    ordered = sorted(roadmap.items, key=lambda item: item.order)
    remaining = [item.skill_id for item in ordered if item.skill_id not in done]
    total = len(ordered)
    finished = total - len(remaining)
    return RoadmapProgress(
        roadmap_id=roadmap.roadmap_id or "",
        total_items=total,
        completed_items=finished,
        percent=round(100 * finished / total, 1) if total else 0.0,
        next_skill_id=remaining[0] if remaining else None,
        remaining_skill_ids=remaining,
    )


async def _progress(store: WorkspaceStore, memory: UserMemory, user: str) -> ProgressResponse:
    profile = await memory.get(user)
    roadmap = None
    if profile.accepted_roadmap_id:
        try:
            accepted = await career.get_roadmap(store, profile.accepted_roadmap_id, user)
            roadmap = _roadmap_progress(accepted, profile.completed_skill_ids)
        except career.ArtifactNotFoundError:
            roadmap = None  # deleted roadmap; the profile still reports completed skills
    return ProgressResponse(profile=profile, roadmap=roadmap)


@router.get("/progress", response_model=ProgressResponse)
async def get_progress(user: User, memory: Memory, store: Store) -> ProgressResponse:
    return await _progress(store, memory, user)


@router.post("/progress/update", response_model=ProgressResponse)
async def update_progress(
    payload: ProgressUpdate, user: User, memory: Memory, store: Store
) -> ProgressResponse:
    if payload.skill_id not in load_taxonomy().by_id:
        raise CareerInputError(f"Unknown skill '{payload.skill_id}'.")
    key = "completed_skill_id" if payload.completed else "uncompleted_skill_id"
    await memory.update(user, **{key: payload.skill_id})
    return await _progress(store, memory, user)


@router.get("/memory", response_model=UserProfile)
async def read_memory(user: User, memory: Memory) -> UserProfile:
    return await memory.get(user)


@router.delete("/memory", status_code=204)
async def delete_memory(user: User, memory: Memory) -> None:
    await memory.delete(user)

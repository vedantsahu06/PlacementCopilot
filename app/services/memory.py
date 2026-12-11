"""Long-term user memory on a LangGraph ``BaseStore``.

What is remembered is deliberately narrow and structured: stated preferences
(target roles, seniority, time budget, short notes), plus progress events the
system records itself (accepted roadmap, completed milestones, interview scores).
Raw conversation messages are never copied into long-term memory; those live in
thread checkpoints, which expire.

Anonymous users (no ``owner_id``) get no long-term memory.
"""

from contextlib import ExitStack
from datetime import UTC, datetime

from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore
from langgraph.store.mongodb import MongoDBStore
from pydantic import Field

from app.config import Settings
from app.schemas.career import InterviewSession
from app.schemas.common import RoleFamily, SchemaModel, Seniority

NAMESPACE = "user_memory"
MEMORY_COLLECTION = "user_memory"
PROFILE_KEY = "profile"
MAX_NOTES = 5
MAX_HISTORY = 10


class InterviewRecord(SchemaModel):
    session_id: str
    role_family: RoleFamily
    answered: int = Field(ge=0)
    average_score: float | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UserProfile(SchemaModel):
    target_role_families: list[RoleFamily] = Field(default_factory=list)
    seniority: Seniority | None = None
    hours_per_week: float | None = Field(default=None, gt=0, le=60)
    weeks_available: int | None = Field(default=None, ge=1, le=52)
    notes: list[str] = Field(default_factory=list, max_length=MAX_NOTES)
    active_resume_id: str | None = None
    accepted_roadmap_id: str | None = None
    completed_skill_ids: list[str] = Field(default_factory=list)
    interviews: list[InterviewRecord] = Field(default_factory=list)
    updated_at: datetime | None = None

    def is_empty(self) -> bool:
        return self.model_dump(exclude={"updated_at"}, exclude_defaults=True) == {}

    def prompt_summary(self) -> str:
        """Compact, factual summary for the agent's system prompt."""

        if self.is_empty():
            return "No saved preferences yet."
        parts = []
        if self.target_role_families:
            parts.append("Target roles: " + ", ".join(f.value for f in self.target_role_families))
        if self.seniority:
            parts.append(f"Seniority: {self.seniority.value}")
        if self.hours_per_week:
            parts.append(f"Study time: {self.hours_per_week:g} h/week")
        if self.weeks_available:
            parts.append(f"Weeks available: {self.weeks_available}")
        if self.accepted_roadmap_id:
            parts.append(f"Accepted roadmap: {self.accepted_roadmap_id}")
        if self.completed_skill_ids:
            parts.append("Completed: " + ", ".join(self.completed_skill_ids[-8:]))
        if self.interviews:
            last = self.interviews[-1]
            score = f"{last.average_score:.0f}" if last.average_score is not None else "n/a"
            parts.append(f"Last mock interview: {last.role_family.value}, average {score}")
        if self.notes:
            parts.append("Notes: " + " | ".join(self.notes))
        return "; ".join(parts) + "."


class UserMemory:
    def __init__(self, store: BaseStore) -> None:
        self.store = store

    @staticmethod
    def _namespace(owner_id: str) -> tuple[str, ...]:
        return (NAMESPACE, owner_id)

    async def get(self, owner_id: str | None) -> UserProfile:
        if owner_id is None:
            return UserProfile()
        item = await self.store.aget(self._namespace(owner_id), PROFILE_KEY)
        return UserProfile.model_validate(item.value) if item is not None else UserProfile()

    async def update(self, owner_id: str | None, **changes: object) -> UserProfile:
        if owner_id is None:
            return UserProfile()
        current = await self.get(owner_id)
        data = current.model_dump()
        for key, value in changes.items():
            if value is None:
                continue
            if key == "note":
                notes = [*data["notes"], str(value).strip()[:200]]
                data["notes"] = notes[-MAX_NOTES:]
            elif key == "target_role_family":
                families = [f for f in data["target_role_families"] if f != value]
                data["target_role_families"] = [value, *families][:3]
            elif key == "completed_skill_id":
                done = [s for s in data["completed_skill_ids"] if s != value]
                data["completed_skill_ids"] = [*done, value]
            elif key == "uncompleted_skill_id":
                data["completed_skill_ids"] = [s for s in data["completed_skill_ids"] if s != value]
            elif key == "interview":
                data["interviews"] = [*data["interviews"], value][-MAX_HISTORY:]
            else:
                data[key] = value
        data["updated_at"] = datetime.now(UTC)
        profile = UserProfile.model_validate(data)
        await self.store.aput(
            self._namespace(owner_id), PROFILE_KEY, profile.model_dump(mode="json")
        )
        return profile

    async def delete(self, owner_id: str) -> None:
        await self.store.adelete(self._namespace(owner_id), PROFILE_KEY)


def open_user_memory(settings: Settings, storage_backend: str, stack: ExitStack) -> UserMemory:
    """Mongo-backed memory alongside Mongo storage, in-process memory otherwise."""

    store: BaseStore
    if storage_backend == "mongo" and settings.mongodb_uri:
        store = stack.enter_context(
            MongoDBStore.from_conn_string(
                settings.mongodb_uri, settings.mongodb_db, MEMORY_COLLECTION
            )
        )
    else:
        store = InMemoryStore()
    return UserMemory(store)


async def record_finished_interview(
    memory: UserMemory, owner_id: str | None, session: InterviewSession
) -> None:
    """Store a summary of a mock interview once every question has been answered."""

    if owner_id is None or session.session_id is None or session.next_question() is not None:
        return
    await memory.update(
        owner_id,
        interview=InterviewRecord(
            session_id=session.session_id,
            role_family=session.role_family,
            answered=len(session.evaluations),
            average_score=session.average_score,
        ).model_dump(mode="json"),
    )

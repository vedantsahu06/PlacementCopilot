"""Per-run context injected into every agent and tool (never checkpointed)."""

from dataclasses import dataclass, field

from app.intelligence.generation.llm import StructuredLLM
from app.services.memory import UserMemory, UserProfile
from app.services.storage import WorkspaceStore


@dataclass
class CopilotContext:
    store: WorkspaceStore
    llm: StructuredLLM
    memory: UserMemory
    owner_id: str | None
    resume_id: str | None
    profile: UserProfile = field(default_factory=UserProfile)

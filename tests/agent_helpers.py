"""Shared builders for agent and graph tests. No network access."""

from pathlib import Path

from app.schemas.api import ResumeBundle
from app.services import workspace
from app.services.storage import MemoryWorkspaceStore
from tests.file_factories import make_docx

FIXTURES = Path(__file__).parent / "fixtures"
RESUME_TEXT = (FIXTURES / "resumes" / "backend_junior.txt").read_text(encoding="utf-8")
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


async def stored_resume(
    store: MemoryWorkspaceStore | None = None,
    owner_id: str | None = None,
) -> tuple[MemoryWorkspaceStore, ResumeBundle]:
    store = store or MemoryWorkspaceStore()
    bundle = await workspace.ingest_resume(
        store, "arjun_mehta_resume.docx", make_docx(RESUME_TEXT), DOCX_MIME, owner_id=owner_id
    )
    return store, bundle

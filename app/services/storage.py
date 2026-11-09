"""Workspace storage boundary: Mongo in production, memory for demos and tests."""

from datetime import UTC, datetime
from typing import Literal, Protocol
from uuid import uuid4

from app.config import Settings
from app.db.mongo import ping_mongo
from app.db.repositories.report_repository import ReportRepository
from app.db.repositories.resume_repository import ResumeRepository
from app.schemas.api import ResumeBundle, ResumeRecord
from app.schemas.ats import ATSReport
from app.schemas.match import MatchReport
from app.schemas.resume import ResumeParse

StorageBackend = Literal["mongo", "memory"]


class WorkspaceStore(Protocol):
    backend: StorageBackend
    persistent: bool

    async def initialize(self) -> None: ...

    async def create_resume(self, record: ResumeRecord, parse: ResumeParse) -> ResumeBundle: ...

    async def get_resume(self, resume_id: str) -> ResumeBundle | None: ...

    async def add_parse(self, resume_id: str, parse: ResumeParse) -> ResumeBundle | None: ...

    async def save_ats(self, report: ATSReport) -> ATSReport: ...

    async def save_match(self, report: MatchReport) -> MatchReport: ...

    async def close(self) -> None: ...


class MongoWorkspaceStore:
    backend: StorageBackend = "mongo"
    persistent = True

    def __init__(self, resumes: ResumeRepository, reports: ReportRepository) -> None:
        self.resumes = resumes
        self.reports = reports

    @classmethod
    def from_db(cls) -> "MongoWorkspaceStore":
        return cls(ResumeRepository.from_db(), ReportRepository.from_db())

    async def initialize(self) -> None:
        await self.resumes.ensure_indexes()
        await self.reports.ensure_indexes()

    async def create_resume(self, record: ResumeRecord, parse: ResumeParse) -> ResumeBundle:
        return await self.resumes.create(record, parse)

    async def get_resume(self, resume_id: str) -> ResumeBundle | None:
        return await self.resumes.get(resume_id)

    async def add_parse(self, resume_id: str, parse: ResumeParse) -> ResumeBundle | None:
        return await self.resumes.add_parse(resume_id, parse)

    async def save_ats(self, report: ATSReport) -> ATSReport:
        return await self.reports.save_ats(report)

    async def save_match(self, report: MatchReport) -> MatchReport:
        return await self.reports.save_match(report)

    async def close(self) -> None:
        return None


class MemoryWorkspaceStore:
    """Ephemeral demo store. Never used when Mongo is reachable in auto mode."""

    backend: StorageBackend = "memory"
    persistent = False

    def __init__(self) -> None:
        self._resumes: dict[str, ResumeRecord] = {}
        self._parses: dict[str, list[ResumeParse]] = {}
        self.ats_reports: list[ATSReport] = []
        self.match_reports: list[MatchReport] = []

    async def initialize(self) -> None:
        return None

    async def create_resume(self, record: ResumeRecord, parse: ResumeParse) -> ResumeBundle:
        if record.resume_id in self._resumes:
            raise ValueError(f"resume {record.resume_id!r} already exists")
        parse = parse.model_copy(update={"resume_id": record.resume_id}, deep=True)
        self._resumes[record.resume_id] = record.model_copy(deep=True)
        self._parses[record.resume_id] = [parse]
        return self._bundle(record.resume_id)

    async def get_resume(self, resume_id: str) -> ResumeBundle | None:
        if resume_id not in self._resumes:
            return None
        return self._bundle(resume_id)

    async def add_parse(self, resume_id: str, parse: ResumeParse) -> ResumeBundle | None:
        if resume_id not in self._resumes:
            return None
        parse = parse.model_copy(update={"resume_id": resume_id}, deep=True)
        self._parses[resume_id].append(parse)
        self._resumes[resume_id] = self._resumes[resume_id].model_copy(
            update={"updated_at": datetime.now(UTC)}
        )
        return self._bundle(resume_id)

    async def save_ats(self, report: ATSReport) -> ATSReport:
        report_id = report.report_id or f"ats_{uuid4().hex}"
        saved = report.model_copy(update={"report_id": report_id}, deep=True)
        self.ats_reports.append(saved)
        return saved

    async def save_match(self, report: MatchReport) -> MatchReport:
        report_id = report.report_id or f"match_{uuid4().hex}"
        saved = report.model_copy(update={"report_id": report_id}, deep=True)
        self.match_reports.append(saved)
        return saved

    async def close(self) -> None:
        return None

    def _bundle(self, resume_id: str) -> ResumeBundle:
        parses = self._parses[resume_id]
        return ResumeBundle(
            resume=self._resumes[resume_id].model_copy(deep=True),
            parse=parses[-1].model_copy(deep=True),
            parse_version=len(parses),
        )


async def build_workspace_store(settings: Settings) -> WorkspaceStore:
    if settings.storage_mode == "memory":
        return MemoryWorkspaceStore()

    if settings.has_mongo:
        if await ping_mongo():
            store = MongoWorkspaceStore.from_db()
            await store.initialize()
            return store
        if settings.storage_mode == "mongo":
            raise RuntimeError("MongoDB is configured but unreachable")
    elif settings.storage_mode == "mongo":
        raise RuntimeError("MONGODB_URI is not configured")

    return MemoryWorkspaceStore()

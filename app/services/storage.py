"""Workspace storage boundary: Mongo in production, memory for demos and tests."""

import logging
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from uuid import uuid4

from app.config import Settings
from app.db.mongo import ping_mongo
from app.db.repositories.artifact_repository import ArtifactKind, ArtifactRepository
from app.db.repositories.report_repository import ReportRepository
from app.db.repositories.resume_repository import ResumeRepository
from app.schemas.api import ResumeBundle, ResumeRecord
from app.schemas.ats import ATSReport
from app.schemas.match import MatchReport
from app.schemas.resume import ResumeParse

StorageBackend = Literal["mongo", "memory"]

logger = logging.getLogger(__name__)


class WorkspaceStore(Protocol):
    backend: StorageBackend
    persistent: bool

    async def initialize(self) -> None: ...

    async def create_resume(self, record: ResumeRecord, parse: ResumeParse) -> ResumeBundle: ...

    async def get_resume(self, resume_id: str) -> ResumeBundle | None: ...

    async def list_resumes(self, owner_id: str, *, limit: int = 50) -> list[ResumeBundle]: ...

    async def add_parse(self, resume_id: str, parse: ResumeParse) -> ResumeBundle | None: ...

    async def save_ats(self, report: ATSReport) -> ATSReport: ...

    async def save_match(self, report: MatchReport) -> MatchReport: ...

    async def get_ats(self, report_id: str) -> ATSReport | None: ...

    async def get_match(self, report_id: str) -> MatchReport | None: ...

    async def put_artifact(
        self,
        kind: ArtifactKind,
        artifact_id: str,
        payload: dict[str, Any],
        *,
        owner_id: str | None,
        resume_id: str | None,
    ) -> None: ...

    async def get_artifact(self, kind: ArtifactKind, artifact_id: str) -> dict[str, Any] | None: ...

    async def artifact_owner(self, kind: ArtifactKind, artifact_id: str) -> str | None: ...

    async def get_artifact_versioned(
        self, kind: ArtifactKind, artifact_id: str
    ) -> tuple[dict[str, Any], str | None, int] | None:
        """Payload, owner and revision, for a later `replace_artifact_if`."""
        ...

    async def replace_artifact_if(
        self,
        kind: ArtifactKind,
        artifact_id: str,
        payload: dict[str, Any],
        *,
        owner_id: str | None,
        expected_rev: int,
    ) -> bool:
        """Compare-and-set: write only if the artifact is still at ``expected_rev``."""
        ...

    async def list_artifacts(
        self,
        kind: ArtifactKind,
        *,
        owner_id: str | None,
        resume_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]: ...

    async def delete_artifact(self, kind: ArtifactKind, artifact_id: str) -> bool: ...

    async def close(self) -> None: ...


class MongoWorkspaceStore:
    backend: StorageBackend = "mongo"
    persistent = True

    def __init__(
        self,
        resumes: ResumeRepository,
        reports: ReportRepository,
        artifacts: ArtifactRepository,
    ) -> None:
        self.resumes = resumes
        self.reports = reports
        self.artifacts = artifacts

    @classmethod
    def from_db(cls) -> "MongoWorkspaceStore":
        return cls(
            ResumeRepository.from_db(), ReportRepository.from_db(), ArtifactRepository.from_db()
        )

    async def initialize(self) -> None:
        await self.resumes.ensure_indexes()
        await self.reports.ensure_indexes()
        await self.artifacts.ensure_indexes()

    async def create_resume(self, record: ResumeRecord, parse: ResumeParse) -> ResumeBundle:
        return await self.resumes.create(record, parse)

    async def get_resume(self, resume_id: str) -> ResumeBundle | None:
        return await self.resumes.get(resume_id)

    async def list_resumes(self, owner_id: str, *, limit: int = 50) -> list[ResumeBundle]:
        return await self.resumes.list_for_owner(owner_id, limit=limit)

    async def add_parse(self, resume_id: str, parse: ResumeParse) -> ResumeBundle | None:
        return await self.resumes.add_parse(resume_id, parse)

    async def save_ats(self, report: ATSReport) -> ATSReport:
        return await self.reports.save_ats(report)

    async def save_match(self, report: MatchReport) -> MatchReport:
        return await self.reports.save_match(report)

    async def get_ats(self, report_id: str) -> ATSReport | None:
        return await self.reports.get_ats(report_id)

    async def get_match(self, report_id: str) -> MatchReport | None:
        return await self.reports.get_match(report_id)

    async def put_artifact(
        self,
        kind: ArtifactKind,
        artifact_id: str,
        payload: dict[str, Any],
        *,
        owner_id: str | None,
        resume_id: str | None,
    ) -> None:
        await self.artifacts.put(kind, artifact_id, payload, owner_id=owner_id, resume_id=resume_id)

    async def get_artifact(self, kind: ArtifactKind, artifact_id: str) -> dict[str, Any] | None:
        return await self.artifacts.get(kind, artifact_id)

    async def artifact_owner(self, kind: ArtifactKind, artifact_id: str) -> str | None:
        return await self.artifacts.owner_of(kind, artifact_id)

    async def get_artifact_versioned(
        self, kind: ArtifactKind, artifact_id: str
    ) -> tuple[dict[str, Any], str | None, int] | None:
        return await self.artifacts.get_versioned(kind, artifact_id)

    async def replace_artifact_if(
        self,
        kind: ArtifactKind,
        artifact_id: str,
        payload: dict[str, Any],
        *,
        owner_id: str | None,
        expected_rev: int,
    ) -> bool:
        return await self.artifacts.replace_if(
            kind, artifact_id, payload, owner_id=owner_id, expected_rev=expected_rev
        )

    async def list_artifacts(
        self,
        kind: ArtifactKind,
        *,
        owner_id: str | None,
        resume_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        return await self.artifacts.list(kind, owner_id=owner_id, resume_id=resume_id, limit=limit)

    async def delete_artifact(self, kind: ArtifactKind, artifact_id: str) -> bool:
        return await self.artifacts.delete(kind, artifact_id)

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
        # kind -> id -> (owner_id, resume_id, created order, payload)
        self._artifacts: dict[ArtifactKind, dict[str, tuple[str | None, str | None, int, dict]]] = {
            kind: {} for kind in ArtifactKind
        }
        # kind -> id -> revision (writes so far)
        self._revs: dict[ArtifactKind, dict[str, int]] = {kind: {} for kind in ArtifactKind}
        self._artifact_seq = 0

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

    async def list_resumes(self, owner_id: str, *, limit: int = 50) -> list[ResumeBundle]:
        owned = [r for r in self._resumes.values() if r.owner_id == owner_id]
        owned.sort(key=lambda r: r.created_at, reverse=True)
        return [self._bundle(r.resume_id) for r in owned[:limit]]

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

    async def get_ats(self, report_id: str) -> ATSReport | None:
        report = next(
            (item for item in self.ats_reports if item.report_id == report_id),
            None,
        )
        return report.model_copy(deep=True) if report is not None else None

    async def get_match(self, report_id: str) -> MatchReport | None:
        report = next(
            (item for item in self.match_reports if item.report_id == report_id),
            None,
        )
        return report.model_copy(deep=True) if report is not None else None

    async def put_artifact(
        self,
        kind: ArtifactKind,
        artifact_id: str,
        payload: dict[str, Any],
        *,
        owner_id: str | None,
        resume_id: str | None,
    ) -> None:
        existing = self._artifacts[kind].get(artifact_id)
        if existing is None:
            self._artifact_seq += 1
            order = self._artifact_seq
        else:
            order = existing[2]
        self._artifacts[kind][artifact_id] = (owner_id, resume_id, order, deepcopy(payload))
        self._revs[kind][artifact_id] = self._revs[kind].get(artifact_id, 0) + 1

    async def get_artifact(self, kind: ArtifactKind, artifact_id: str) -> dict[str, Any] | None:
        item = self._artifacts[kind].get(artifact_id)
        return deepcopy(item[3]) if item is not None else None

    async def artifact_owner(self, kind: ArtifactKind, artifact_id: str) -> str | None:
        item = self._artifacts[kind].get(artifact_id)
        return item[0] if item is not None else None

    async def get_artifact_versioned(
        self, kind: ArtifactKind, artifact_id: str
    ) -> tuple[dict[str, Any], str | None, int] | None:
        item = self._artifacts[kind].get(artifact_id)
        if item is None:
            return None
        return deepcopy(item[3]), item[0], self._revs[kind].get(artifact_id, 0)

    async def replace_artifact_if(
        self,
        kind: ArtifactKind,
        artifact_id: str,
        payload: dict[str, Any],
        *,
        owner_id: str | None,
        expected_rev: int,
    ) -> bool:
        # No await between the check and the write, so this is atomic on the event loop.
        item = self._artifacts[kind].get(artifact_id)
        if item is None or item[0] != owner_id:
            return False
        if self._revs[kind].get(artifact_id, 0) != expected_rev:
            return False
        self._artifacts[kind][artifact_id] = (item[0], item[1], item[2], deepcopy(payload))
        self._revs[kind][artifact_id] = expected_rev + 1
        return True

    async def list_artifacts(
        self,
        kind: ArtifactKind,
        *,
        owner_id: str | None,
        resume_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        items = [
            item
            for item in self._artifacts[kind].values()
            # Owner always filters: None is the anonymous owner, never "any owner".
            if item[0] == owner_id and (resume_id is None or item[1] == resume_id)
        ]
        items.sort(key=lambda item: -item[2])
        return [deepcopy(item[3]) for item in items[:limit]]

    async def delete_artifact(self, kind: ArtifactKind, artifact_id: str) -> bool:
        self._revs[kind].pop(artifact_id, None)
        return self._artifacts[kind].pop(artifact_id, None) is not None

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
        logger.warning(
            "STORAGE_MODE=auto: MongoDB is unreachable, using the in-memory store. "
            "Data will be lost on restart."
        )
    elif settings.storage_mode == "mongo":
        raise RuntimeError("MONGODB_URI is not configured")

    return MemoryWorkspaceStore()

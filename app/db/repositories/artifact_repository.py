"""Generic repository for generated career artifacts.

Each kind lives in its own collection, so indexes and retention can differ per kind,
but they share one storage contract: an ID, the owning user, the source resume,
timestamps, and a validated JSON payload.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pymongo import ASCENDING, DESCENDING

from app.db.mongo import get_db


class ArtifactKind(StrEnum):
    SKILL_GAP = "skill_gap"
    ROADMAP = "roadmap"
    INTERVIEW_SESSION = "interview_session"
    RESUME_FEEDBACK = "resume_feedback"
    RESUME_IMPROVEMENT = "resume_improvement"
    JOB_FIT = "job_fit"
    UPLOADED_JD = "uploaded_jd"


COLLECTIONS: dict[ArtifactKind, str] = {
    ArtifactKind.SKILL_GAP: "skill_gaps",
    ArtifactKind.ROADMAP: "roadmaps",
    ArtifactKind.INTERVIEW_SESSION: "interview_sessions",
    ArtifactKind.RESUME_FEEDBACK: "resume_feedback",
    ArtifactKind.RESUME_IMPROVEMENT: "resume_improvements",
    ArtifactKind.JOB_FIT: "job_fits",
    ArtifactKind.UPLOADED_JD: "uploaded_jds",
}

ID_PREFIX: dict[ArtifactKind, str] = {
    ArtifactKind.SKILL_GAP: "gap",
    ArtifactKind.ROADMAP: "rmap",
    ArtifactKind.INTERVIEW_SESSION: "intv",
    ArtifactKind.RESUME_FEEDBACK: "fdbk",
    ArtifactKind.RESUME_IMPROVEMENT: "impr",
    ArtifactKind.JOB_FIT: "fit",
    ArtifactKind.UPLOADED_JD: "jdu",
}

# `_rev` counts writes. State transitions use it for compare-and-set: a write that was
# computed from revision N lands only if the document is still at N.
_INTERNAL = {"_id", "_kind", "_owner_id", "_resume_id", "_created_at", "_updated_at", "_rev"}


class ArtifactRepository:
    def __init__(self, database: Any) -> None:
        self.database = database

    @classmethod
    def from_db(cls) -> "ArtifactRepository":
        return cls(get_db())

    def _collection(self, kind: ArtifactKind) -> Any:
        return self.database[COLLECTIONS[kind]]

    async def ensure_indexes(self) -> None:
        for kind in ArtifactKind:
            collection = self._collection(kind)
            await collection.create_index(
                [("_owner_id", ASCENDING), ("_created_at", DESCENDING)],
                name=f"ix_{kind.value}_owner_created",
            )
            await collection.create_index(
                [("_resume_id", ASCENDING), ("_created_at", DESCENDING)],
                name=f"ix_{kind.value}_resume_created",
            )

    async def put(
        self,
        kind: ArtifactKind,
        artifact_id: str,
        payload: dict[str, Any],
        *,
        owner_id: str | None,
        resume_id: str | None,
    ) -> None:
        now = datetime.now(UTC)
        document = {
            **payload,
            "_id": artifact_id,
            "_kind": kind.value,
            "_owner_id": owner_id,
            "_resume_id": resume_id,
            "_updated_at": now,
        }
        await self._collection(kind).update_one(
            {"_id": artifact_id},
            {"$set": document, "$setOnInsert": {"_created_at": now}, "$inc": {"_rev": 1}},
            upsert=True,
        )

    async def get_versioned(
        self, kind: ArtifactKind, artifact_id: str
    ) -> tuple[dict[str, Any], str | None, int] | None:
        """Payload, owner and revision (documents written before revisions read as 0)."""

        document = await self._collection(kind).find_one({"_id": artifact_id})
        if document is None:
            return None
        return _public(document), document.get("_owner_id"), int(document.get("_rev") or 0)

    async def replace_if(
        self,
        kind: ArtifactKind,
        artifact_id: str,
        payload: dict[str, Any],
        *,
        owner_id: str | None,
        expected_rev: int,
    ) -> bool:
        """Atomically write ``payload`` if the artifact is still at ``expected_rev``."""

        # `$in: [0, None]` also matches documents that have no `_rev` field yet.
        rev_filter: Any = expected_rev if expected_rev else {"$in": [0, None]}
        result = await self._collection(kind).update_one(
            {"_id": artifact_id, "_owner_id": owner_id, "_rev": rev_filter},
            {
                "$set": {
                    **payload,
                    "_updated_at": datetime.now(UTC),
                    "_rev": expected_rev + 1,
                }
            },
        )
        return bool(result.matched_count)

    async def get(self, kind: ArtifactKind, artifact_id: str) -> dict[str, Any] | None:
        document = await self._collection(kind).find_one({"_id": artifact_id})
        if document is None:
            return None
        return _public(document)

    async def owner_of(self, kind: ArtifactKind, artifact_id: str) -> str | None:
        document = await self._collection(kind).find_one(
            {"_id": artifact_id}, projection={"_owner_id": 1}
        )
        return None if document is None else document.get("_owner_id")

    async def list(
        self,
        kind: ArtifactKind,
        *,
        owner_id: str | None,
        resume_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        # Owner always filters: None is the anonymous owner, never "any owner".
        query: dict[str, Any] = {"_owner_id": owner_id}
        if resume_id is not None:
            query["_resume_id"] = resume_id
        cursor = self._collection(kind).find(query).sort("_created_at", DESCENDING).limit(limit)
        return [_public(document) async for document in cursor]

    async def delete(self, kind: ArtifactKind, artifact_id: str) -> bool:
        result = await self._collection(kind).delete_one({"_id": artifact_id})
        return bool(result.deleted_count)


def _public(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key not in _INTERNAL}

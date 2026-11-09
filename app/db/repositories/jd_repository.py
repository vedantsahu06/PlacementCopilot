"""Raw async PyMongo repository for the curated job-description corpus."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, ReplaceOne

from app.db.mongo import get_db
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jd import JobDescription

COLLECTION_NAME = "jd_corpus"


@dataclass(frozen=True, slots=True)
class UpsertResult:
    upserted: int = 0
    modified: int = 0
    matched: int = 0

    @property
    def written(self) -> int:
        return self.upserted + self.modified


class JDRepository:
    """Repository boundary kept intentionally small and explicit."""

    def __init__(self, collection: Any) -> None:
        self.collection = collection

    @classmethod
    def from_db(cls) -> "JDRepository":
        return cls(get_db()[COLLECTION_NAME])

    async def ensure_indexes(self) -> None:
        await self.collection.create_index(
            [("source_url", ASCENDING)],
            unique=True,
            name="uq_jd_source_url",
        )
        await self.collection.create_index(
            [("role_family", ASCENDING), ("seniority", ASCENDING)],
            name="ix_jd_family_seniority",
        )
        await self.collection.create_index(
            [("corpus_version", ASCENDING)],
            name="ix_jd_corpus_version",
        )

    async def upsert_many(self, entries: Sequence[JobDescription]) -> UpsertResult:
        if not entries:
            return UpsertResult()

        now = datetime.now(UTC)
        operations = [
            ReplaceOne({"_id": entry.id}, self._document(entry, now), upsert=True)
            for entry in entries
        ]
        result = await self.collection.bulk_write(operations, ordered=False)
        return UpsertResult(
            upserted=int(getattr(result, "upserted_count", 0)),
            modified=int(getattr(result, "modified_count", 0)),
            matched=int(getattr(result, "matched_count", 0)),
        )

    async def get_by_id(self, entry_id: str) -> JobDescription | None:
        document = await self.collection.find_one({"_id": entry_id})
        return _to_schema(document) if document else None

    async def list_by_family(
        self,
        family: RoleFamily,
        seniority: Seniority | None = None,
    ) -> list[JobDescription]:
        query: dict[str, str] = {"role_family": family.value}
        if seniority is not None:
            query["seniority"] = seniority.value
        cursor = self.collection.find(query).sort(
            [("seniority", ASCENDING), ("company", ASCENDING)]
        )
        documents = await cursor.to_list(length=None)
        return [_to_schema(document) for document in documents]

    async def count(self, query: dict[str, Any] | None = None) -> int:
        return int(await self.collection.count_documents(query or {}))

    def _document(self, entry: JobDescription, ingested_at: datetime) -> dict[str, Any]:
        document = entry.model_dump(mode="json")
        document["_id"] = entry.id
        document["ingested_at"] = ingested_at
        return document


def _to_schema(document: dict[str, Any]) -> JobDescription:
    payload = {key: value for key, value in document.items() if key not in {"_id", "ingested_at"}}
    return JobDescription.model_validate(payload)

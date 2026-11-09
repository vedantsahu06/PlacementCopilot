"""Raw async PyMongo repository for resumes and versioned parse results."""

from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, DESCENDING

from app.db.mongo import get_db
from app.schemas.api import ResumeBundle, ResumeRecord
from app.schemas.resume import ResumeParse

RESUMES_COLLECTION = "resumes"
PARSES_COLLECTION = "resume_parses"


class ResumeRepository:
    def __init__(self, resumes: Any, parses: Any) -> None:
        self.resumes = resumes
        self.parses = parses

    @classmethod
    def from_db(cls) -> "ResumeRepository":
        database = get_db()
        return cls(database[RESUMES_COLLECTION], database[PARSES_COLLECTION])

    async def ensure_indexes(self) -> None:
        await self.resumes.create_index(
            [("sha256", ASCENDING)],
            name="ix_resume_sha256",
        )
        await self.resumes.create_index(
            [("created_at", DESCENDING)],
            name="ix_resume_created_at",
        )
        await self.parses.create_index(
            [("resume_id", ASCENDING), ("version", DESCENDING)],
            unique=True,
            name="uq_resume_parse_version",
        )

    async def create(self, record: ResumeRecord, parse: ResumeParse) -> ResumeBundle:
        parse = parse.model_copy(update={"resume_id": record.resume_id})
        await self.resumes.insert_one(_resume_document(record))
        await self.parses.insert_one(_parse_document(record.resume_id, 1, parse))
        return ResumeBundle(resume=record, parse=parse, parse_version=1)

    async def get(self, resume_id: str) -> ResumeBundle | None:
        resume_document = await self.resumes.find_one({"_id": resume_id})
        if resume_document is None:
            return None
        parse_document = await self.parses.find_one(
            {"resume_id": resume_id},
            sort=[("version", DESCENDING)],
        )
        if parse_document is None:
            return None
        return _to_bundle(resume_document, parse_document)

    async def add_parse(self, resume_id: str, parse: ResumeParse) -> ResumeBundle | None:
        resume_document = await self.resumes.find_one({"_id": resume_id})
        if resume_document is None:
            return None
        latest = await self.parses.find_one(
            {"resume_id": resume_id},
            sort=[("version", DESCENDING)],
        )
        next_version = int(latest["version"]) + 1 if latest else 1
        parse = parse.model_copy(update={"resume_id": resume_id})
        await self.parses.insert_one(_parse_document(resume_id, next_version, parse))

        updated_at = datetime.now(UTC)
        await self.resumes.update_one(
            {"_id": resume_id},
            {"$set": {"updated_at": updated_at.isoformat()}},
        )
        resume_document = dict(resume_document)
        resume_document["updated_at"] = updated_at.isoformat()
        return _to_bundle(
            resume_document,
            {
                "resume_id": resume_id,
                "version": next_version,
                "parse": parse.model_dump(mode="json"),
            },
        )


def _resume_document(record: ResumeRecord) -> dict[str, Any]:
    document = record.model_dump(mode="json")
    document["_id"] = record.resume_id
    return document


def _parse_document(resume_id: str, version: int, parse: ResumeParse) -> dict[str, Any]:
    return {
        "_id": f"{resume_id}_v{version}",
        "resume_id": resume_id,
        "version": version,
        "parse": parse.model_dump(mode="json"),
        "created_at": datetime.now(UTC).isoformat(),
    }


def _to_bundle(resume_document: dict[str, Any], parse_document: dict[str, Any]) -> ResumeBundle:
    payload = {key: value for key, value in resume_document.items() if key != "_id"}
    return ResumeBundle(
        resume=ResumeRecord.model_validate(payload),
        parse=ResumeParse.model_validate(parse_document["parse"]),
        parse_version=int(parse_document["version"]),
    )

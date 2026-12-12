import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pymongo import ASCENDING, DESCENDING

from app.db.repositories.report_repository import ReportRepository
from app.db.repositories.resume_repository import ResumeRepository
from app.intelligence.scoring import score_ats, score_match
from app.schemas.api import ResumeRecord
from app.schemas.jd import JobDescription
from app.schemas.resume import ResumeParse

FIXTURES = Path(__file__).parent / "fixtures"


class FakeCollection:
    def __init__(self) -> None:
        self.documents: dict[str, dict[str, Any]] = {}
        self.indexes: list[tuple[list[tuple[str, int]], dict[str, Any]]] = []

    async def create_index(
        self,
        keys: list[tuple[str, int]],
        **kwargs: Any,
    ) -> str:
        self.indexes.append((keys, kwargs))
        return str(kwargs["name"])

    async def insert_one(self, document: dict[str, Any]) -> None:
        document_id = document["_id"]
        if document_id in self.documents:
            raise ValueError(f"duplicate key {document_id!r}")
        self.documents[document_id] = dict(document)

    async def find_one(
        self,
        query: dict[str, Any],
        sort: list[tuple[str, int]] | None = None,
    ) -> dict[str, Any] | None:
        matches = [
            dict(document)
            for document in self.documents.values()
            if all(document.get(key) == value for key, value in query.items())
        ]
        if sort:
            for field, direction in reversed(sort):
                matches.sort(
                    key=lambda document: document[field],
                    reverse=direction == DESCENDING,
                )
        return matches[0] if matches else None

    async def update_one(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
    ) -> None:
        document = await self.find_one(query)
        if document is None:
            return
        document.update(update.get("$set", {}))
        self.documents[document["_id"]] = document


def load_parse() -> ResumeParse:
    payload = json.loads((FIXTURES / "resume_parse_backend.json").read_text(encoding="utf-8"))
    return ResumeParse.model_validate(payload)


def load_jd() -> JobDescription:
    payload = json.loads((FIXTURES / "jd_backend_mid.json").read_text(encoding="utf-8"))
    return JobDescription.model_validate(payload)


def resume_record(resume_id: str = "res_test") -> ResumeRecord:
    now = datetime(2026, 11, 9, 10, 0, tzinfo=UTC)
    return ResumeRecord(
        resume_id=resume_id,
        filename="arjun_mehta_resume.pdf",
        file_type="pdf",
        size_bytes=1024,
        sha256="a" * 64,
        text_hash="b" * 64,
        page_count=1,
        text="Arjun Mehta backend resume",
        created_at=now,
        updated_at=now,
    )


async def test_resume_repository_creates_and_versions_parses() -> None:
    resumes = FakeCollection()
    parses = FakeCollection()
    repository = ResumeRepository(resumes, parses)
    record = resume_record()
    parse = load_parse()

    created = await repository.create(record, parse)

    assert created.parse_version == 1
    assert created.parse.resume_id == record.resume_id
    assert await repository.get(record.resume_id) == created

    corrected = parse.model_copy(update={"summary": "Corrected summary."})
    updated = await repository.add_parse(record.resume_id, corrected)

    assert updated is not None
    assert updated.parse_version == 2
    assert updated.parse.summary == "Corrected summary."
    assert (await repository.get(record.resume_id)).parse_version == 2


async def test_resume_repository_returns_none_for_unknown_ids() -> None:
    repository = ResumeRepository(FakeCollection(), FakeCollection())

    assert await repository.get("res_missing") is None
    assert await repository.add_parse("res_missing", load_parse()) is None


async def test_resume_repository_ensures_named_indexes() -> None:
    resumes = FakeCollection()
    parses = FakeCollection()
    repository = ResumeRepository(resumes, parses)

    await repository.ensure_indexes()

    assert {kwargs["name"] for _, kwargs in resumes.indexes} == {
        "ix_resume_sha256",
        "ix_resume_created_at",
        "ix_resume_owner_created",
    }
    assert {kwargs["name"] for _, kwargs in parses.indexes} == {"uq_resume_parse_version"}
    unique_index = next(
        keys for keys, kwargs in parses.indexes if kwargs["name"] == "uq_resume_parse_version"
    )
    assert unique_index == [("resume_id", ASCENDING), ("version", DESCENDING)]


async def test_report_repository_persists_ats_and_match_reports() -> None:
    ats_collection = FakeCollection()
    match_collection = FakeCollection()
    repository = ReportRepository(ats_collection, match_collection)
    parse = load_parse()
    jd = load_jd()

    ats = await repository.save_ats(score_ats(parse, [jd]))
    match = await repository.save_match(score_match(parse, jd, as_of=date(2026, 11, 9)))

    assert ats.report_id.startswith("ats_")
    assert match.report_id.startswith("match_")
    assert ats_collection.documents[ats.report_id]["resume_id"] == parse.resume_id
    assert match_collection.documents[match.report_id]["target_jd_id"] == jd.id
    assert "created_at" in ats_collection.documents[ats.report_id]

from types import SimpleNamespace
from typing import Any

from pymongo import ASCENDING

from app.db.repositories.jd_repository import JDRepository, UpsertResult
from app.intelligence.jd.corpus import CORPUS_PATH, load_corpus
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jd import JobDescription


class FakeCursor:
    def __init__(self, documents: list[dict[str, Any]]) -> None:
        self.documents = documents

    def sort(self, keys: list[tuple[str, int]]) -> "FakeCursor":
        for field, direction in reversed(keys):
            self.documents.sort(key=lambda document: document[field], reverse=direction == -1)
        return self

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        return list(self.documents if length is None else self.documents[:length])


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

    async def bulk_write(self, operations: list[Any], ordered: bool = True) -> SimpleNamespace:
        upserted = 0
        modified = 0
        matched = 0
        for operation in operations:
            entry_id = operation._filter["_id"]
            document = dict(operation._doc)
            existing = self.documents.get(entry_id)
            if existing is None:
                upserted += 1
            else:
                matched += 1
                if existing != document:
                    modified += 1
            self.documents[entry_id] = document
        return SimpleNamespace(
            upserted_count=upserted,
            modified_count=modified,
            matched_count=matched,
        )

    async def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        document = self.documents.get(query["_id"])
        return dict(document) if document is not None else None

    def find(self, query: dict[str, Any]) -> FakeCursor:
        matches = [
            dict(document)
            for document in self.documents.values()
            if all(document.get(key) == value for key, value in query.items())
        ]
        return FakeCursor(matches)

    async def count_documents(self, query: dict[str, Any]) -> int:
        return sum(
            1
            for document in self.documents.values()
            if all(document.get(key) == value for key, value in query.items())
        )


def _entry(
    family: RoleFamily,
    seniority: Seniority,
) -> JobDescription:
    return next(
        entry
        for entry in load_corpus(CORPUS_PATH)
        if entry.role_family == family and entry.seniority == seniority
    )


async def test_ensure_indexes_are_named_and_unique() -> None:
    collection = FakeCollection()
    repository = JDRepository(collection)

    await repository.ensure_indexes()

    names = {kwargs["name"] for _, kwargs in collection.indexes}
    assert names == {"uq_jd_source_url", "ix_jd_family_seniority", "ix_jd_corpus_version"}
    unique_index = next(
        keys for keys, kwargs in collection.indexes if kwargs["name"] == "uq_jd_source_url"
    )
    assert unique_index == [("source_url", ASCENDING)]
    assert any(kwargs.get("unique") for _, kwargs in collection.indexes)


async def test_upsert_get_and_count_round_trip() -> None:
    entries = [
        _entry(RoleFamily.BACKEND, Seniority.JUNIOR),
        _entry(RoleFamily.BACKEND, Seniority.MID),
    ]
    collection = FakeCollection()
    repository = JDRepository(collection)

    result = await repository.upsert_many(entries)

    assert result == UpsertResult(upserted=2)
    assert await repository.count() == 2
    assert await repository.count({"role_family": "backend"}) == 2
    assert await repository.count({"role_family": "frontend"}) == 0
    for entry in entries:
        document = collection.documents[entry.id]
        assert document["_id"] == entry.id
        assert "ingested_at" in document

    loaded = await repository.get_by_id(entries[0].id)
    assert loaded == entries[0]
    assert await repository.get_by_id("jd_missing") is None


async def test_upsert_is_an_idempotent_replace() -> None:
    entry = _entry(RoleFamily.FRONTEND, Seniority.JUNIOR)
    collection = FakeCollection()
    repository = JDRepository(collection)

    first = await repository.upsert_many([entry])
    second = await repository.upsert_many([entry])

    assert first.upserted == 1
    assert second.upserted == 0
    assert second.matched == 1
    assert await repository.count() == 1
    assert collection.documents[entry.id]["id"] == entry.id


async def test_upsert_many_with_no_entries_is_a_no_op() -> None:
    repository = JDRepository(FakeCollection())

    assert await repository.upsert_many([]) == UpsertResult()


async def test_list_by_family_filters_and_sorts() -> None:
    frontend_junior = _entry(RoleFamily.FRONTEND, Seniority.JUNIOR)
    backend_mid = _entry(RoleFamily.BACKEND, Seniority.MID)
    backend_senior = _entry(RoleFamily.BACKEND, Seniority.SENIOR)
    collection = FakeCollection()
    repository = JDRepository(collection)
    await repository.upsert_many([frontend_junior, backend_mid, backend_senior])

    backend = await repository.list_by_family(RoleFamily.BACKEND)
    backend_mid_only = await repository.list_by_family(RoleFamily.BACKEND, Seniority.MID)
    frontend = await repository.list_by_family(RoleFamily.FRONTEND, Seniority.JUNIOR)

    assert {entry.id for entry in backend} == {backend_mid.id, backend_senior.id}
    assert [entry.id for entry in backend_mid_only] == [backend_mid.id]
    assert [entry.id for entry in frontend] == [frontend_junior.id]

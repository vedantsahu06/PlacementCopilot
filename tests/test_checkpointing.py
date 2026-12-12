"""TTL reconciliation logic, exercised against a fake database."""

from typing import Any

from app.copilot.checkpointing import reconcile_ttl_index


class FakeCollection:
    def __init__(self, indexes: list[dict[str, Any]]) -> None:
        self.indexes = indexes

    def list_indexes(self) -> list[dict[str, Any]]:
        return self.indexes


class FakeDb:
    def __init__(self, collections: dict[str, FakeCollection]) -> None:
        self.collections = collections
        self.commands: list[dict[str, Any]] = []

    def list_collection_names(self) -> list[str]:
        return list(self.collections)

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections[name]

    def command(self, command: dict[str, Any]) -> None:
        self.commands.append(command)


def _ttl_index(seconds: int) -> dict[str, Any]:
    return {"name": "created_at_1", "key": {"created_at": 1}, "expireAfterSeconds": seconds}


def test_conflicting_ttl_is_updated_with_collmod() -> None:
    db = FakeDb({"cp": FakeCollection([{"name": "_id_", "key": {"_id": 1}}, _ttl_index(86400)])})
    assert reconcile_ttl_index(db, "cp", 2592000) is True  # type: ignore[arg-type]
    assert db.commands == [
        {"collMod": "cp", "index": {"name": "created_at_1", "expireAfterSeconds": 2592000}}
    ]


def test_matching_ttl_and_missing_collection_are_left_alone() -> None:
    db = FakeDb({"cp": FakeCollection([_ttl_index(60)])})
    assert reconcile_ttl_index(db, "cp", 60) is False  # type: ignore[arg-type]
    assert reconcile_ttl_index(db, "missing", 60) is False  # type: ignore[arg-type]
    assert db.commands == []

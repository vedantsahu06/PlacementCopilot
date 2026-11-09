import json
from types import SimpleNamespace

import pytest

from app.db.repositories.jd_repository import UpsertResult
from app.intelligence.jd.corpus import CORPUS_PATH
from scripts.ingest_jds import ingest_corpus, main


class FakeRepository:
    def __init__(self) -> None:
        self.entries = []
        self.indexes_ready = False

    async def ensure_indexes(self) -> None:
        self.indexes_ready = True

    async def upsert_many(self, entries):  # type: ignore[no-untyped-def]
        self.entries = list(entries)
        return UpsertResult(upserted=len(self.entries))


async def test_dry_run_validates_without_touching_a_repository() -> None:
    result = await ingest_corpus(CORPUS_PATH, apply=False)

    assert result.dry_run is True
    assert result.written == 0
    assert result.manifest.total == 96
    assert result.manifest.corpus_version == "1.0.0"


async def test_apply_writes_the_validated_corpus_through_the_repository() -> None:
    repository = FakeRepository()

    result = await ingest_corpus(CORPUS_PATH, apply=True, repository=repository)  # type: ignore[arg-type]

    assert result.dry_run is False
    assert repository.indexes_ready is True
    assert len(repository.entries) == 96
    assert result.written == 96


async def test_apply_requires_a_configured_mongo_uri(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "scripts.ingest_jds.get_settings",
        lambda: SimpleNamespace(has_mongo=False),
    )

    with pytest.raises(RuntimeError, match="MONGODB_URI"):
        await ingest_corpus(CORPUS_PATH, apply=True, repository=None)


def test_cli_dry_run_prints_the_manifest(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--dry-run"]) == 0

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "validated"
    assert output["dry_run"] is True
    assert output["total"] == 96


def test_cli_rejects_an_unexpected_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--dry-run", "--version", "9.9.9"]) == 1

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "error"
    assert "expected corpus version 9.9.9" in output["issues"][0]

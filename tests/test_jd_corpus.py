from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from app.intelligence.jd.corpus import (
    CORPUS_PATH,
    CorpusValidationError,
    load_and_validate_corpus,
    load_corpus,
    validate_corpus,
)
from app.schemas.common import ROLE_FAMILIES, RoleFamily, Seniority


def test_committed_corpus_has_the_expected_shape() -> None:
    entries, manifest = load_and_validate_corpus(CORPUS_PATH)

    assert manifest.corpus_version == "1.0.0"
    assert manifest.total == 96
    assert manifest.generated_at == date.today()
    assert set(manifest.by_family) == set(ROLE_FAMILIES)
    assert all(count == 8 for count in manifest.by_family.values())
    assert manifest.by_seniority == {
        Seniority.JUNIOR: 24,
        Seniority.MID: 48,
        Seniority.SENIOR: 24,
    }
    assert len({entry.id for entry in entries}) == 96
    assert len({str(entry.source_url) for entry in entries}) == 96
    assert all(entry.verified for entry in entries)
    assert all(str(entry.source_url).startswith("https://himalayas.app/") for entry in entries)
    assert all(40 <= len(entry.raw_text) <= 800 for entry in entries)
    assert all(entry.requirements.required_skills for entry in entries)


def test_committed_corpus_has_four_mid_entries_per_family() -> None:
    entries, _ = load_and_validate_corpus(CORPUS_PATH)
    counts = Counter((entry.role_family, entry.seniority) for entry in entries)

    for family in ROLE_FAMILIES:
        assert counts[(family, Seniority.JUNIOR)] == 2
        assert counts[(family, Seniority.MID)] == 4
        assert counts[(family, Seniority.SENIOR)] == 2


def test_validate_corpus_reports_a_broken_seniority_mix() -> None:
    entries = load_corpus(CORPUS_PATH)
    broken = list(entries)
    index = next(
        index
        for index, entry in enumerate(broken)
        if entry.role_family == RoleFamily.BACKEND and entry.seniority == Seniority.SENIOR
    )
    broken[index] = broken[index].model_copy(update={"seniority": Seniority.MID})

    with pytest.raises(CorpusValidationError) as error:
        validate_corpus(broken)

    assert "backend/senior: expected 2 entries, found 1" in error.value.issues
    assert "backend/mid: expected 4 entries, found 5" in error.value.issues


def test_validate_corpus_reports_duplicate_ids_and_urls() -> None:
    entries = load_corpus(CORPUS_PATH)
    duplicate = entries[1].model_copy(update={"id": entries[0].id})

    with pytest.raises(CorpusValidationError) as error:
        validate_corpus([*entries, duplicate])

    issues = "\n".join(error.value.issues)
    assert "duplicate ids" in issues
    assert "duplicate company-role-location" in issues


def test_load_corpus_rejects_malformed_json(tmp_path: Path) -> None:
    path = tmp_path / "corpus.jsonl"
    path.write_text('{"id": "broken"}\n', encoding="utf-8")

    with pytest.raises(CorpusValidationError, match="line 1"):
        load_corpus(path)


def test_load_and_validate_checks_the_requested_version() -> None:
    with pytest.raises(CorpusValidationError, match="expected corpus version 9.9.9"):
        load_and_validate_corpus(CORPUS_PATH, expected_version="9.9.9")

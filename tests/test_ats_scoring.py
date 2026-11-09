import json
from pathlib import Path

import pytest

from app.intelligence.jd.corpus import load_corpus
from app.intelligence.scoring import score_ats, score_ats_for_role
from app.schemas import (
    ATSReport,
    ATSWeights,
    JobDescription,
    ResumeParse,
    RoleFamily,
    Seniority,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load_resume() -> ResumeParse:
    payload = json.loads((FIXTURES / "resume_parse_backend.json").read_text(encoding="utf-8"))
    return ResumeParse.model_validate(payload)


def load_jd() -> JobDescription:
    payload = json.loads((FIXTURES / "jd_backend_mid.json").read_text(encoding="utf-8"))
    return JobDescription.model_validate(payload)


def component_scores(report: ATSReport) -> dict[str, tuple[float, float]]:
    return {item.component.value: (item.score, item.weighted_score) for item in report.components}


def test_ats_fixture_produces_fixed_component_and_total_scores() -> None:
    report = score_ats(load_resume(), [load_jd()])

    assert report.total_score == 84.65
    assert component_scores(report) == {
        "parsing": (100.0, 20.0),
        "section_structure": (95.0, 14.25),
        "contact_info": (100.0, 5.0),
        "keyword_coverage": (54.67, 16.4),
        "keyword_relevance": (100.0, 10.0),
        "formatting_length": (100.0, 10.0),
        "bullet_quality": (90.0, 9.0),
    }
    assert report.keyword_matches == ["python", "fastapi", "postgresql", "redis"]
    assert report.missing_keywords == ["docker", "aws", "kubernetes", "ci_cd"]
    assert report.target_jd_ids == ["jd_backend_mid_001"]
    assert report.target_role_family == RoleFamily.BACKEND


def test_ats_report_is_reproducible_apart_from_the_timestamp() -> None:
    first = score_ats(load_resume(), [load_jd()])
    second = score_ats(load_resume(), [load_jd()])

    assert first.model_dump(exclude={"generated_at"}) == second.model_dump(exclude={"generated_at"})


def test_ats_respects_custom_weights_without_rebalancing() -> None:
    weights = ATSWeights(
        parsing=10,
        section_structure=15,
        contact_info=5,
        keyword_coverage=40,
        keyword_relevance=10,
        formatting_length=10,
        bullet_quality=10,
    )
    report = score_ats(load_resume(), [load_jd()], weights=weights)

    assert report.weights == weights
    assert report.total_score == round(sum(item.weighted_score for item in report.components), 2)


def test_ats_role_wrapper_uses_every_matching_corpus_entry() -> None:
    corpus = load_corpus()
    report = score_ats_for_role(load_resume(), RoleFamily.BACKEND, corpus)

    expected_ids = [entry.id for entry in corpus if entry.role_family == RoleFamily.BACKEND]
    assert len(expected_ids) == 8
    assert report.target_jd_ids == expected_ids
    assert report.target_role_family == RoleFamily.BACKEND
    assert report.total_score == round(sum(item.weighted_score for item in report.components), 2)


def test_ats_role_wrapper_rejects_a_missing_seniority_slice() -> None:
    with pytest.raises(ValueError, match="no corpus entries for backend/senior"):
        score_ats_for_role(
            load_resume(),
            RoleFamily.BACKEND,
            [],
            seniority=Seniority.SENIOR,
        )


def test_ats_rejects_mixed_role_families_without_an_explicit_target() -> None:
    backend = load_jd()
    frontend = backend.model_copy(
        update={"id": "jd_frontend_mid_001", "role_family": RoleFamily.FRONTEND}
    )

    with pytest.raises(ValueError, match="one role family"):
        score_ats(load_resume(), [backend, frontend])

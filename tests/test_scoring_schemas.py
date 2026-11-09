import json
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.intelligence.scoring import score_match
from app.schemas import (
    JobDescription,
    MatchComponentScore,
    MatchDimension,
    MatchReport,
    MatchWeights,
    ResumeParse,
    RoleFamily,
    RoleInsights,
    Seniority,
    SkillCategory,
    SkillDemand,
)

FIXTURES = Path(__file__).parent / "fixtures"


def match_payload() -> dict:
    resume_payload = json.loads(
        (FIXTURES / "resume_parse_backend.json").read_text(encoding="utf-8")
    )
    jd_payload = json.loads((FIXTURES / "jd_backend_mid.json").read_text(encoding="utf-8"))
    report = score_match(
        ResumeParse.model_validate(resume_payload),
        JobDescription.model_validate(jd_payload),
        as_of=date(2026, 11, 9),
    )
    return report.model_dump(mode="json")


def test_match_weights_match_the_agreed_values_and_total_one_hundred() -> None:
    weights = MatchWeights()

    assert weights.as_dict() == {
        MatchDimension.REQUIRED_SKILLS: 35,
        MatchDimension.PREFERRED_SKILLS: 10,
        MatchDimension.EXPERIENCE: 20,
        MatchDimension.EDUCATION: 10,
        MatchDimension.PROJECT_RELEVANCE: 15,
        MatchDimension.SENIORITY: 10,
    }
    with pytest.raises(ValidationError, match="total exactly 100"):
        MatchWeights(required_skills=30)


def test_match_component_rejects_inconsistent_weighted_scores() -> None:
    with pytest.raises(ValidationError, match="weighted_score"):
        MatchComponentScore(
            dimension=MatchDimension.REQUIRED_SKILLS,
            weight=35,
            score=60,
            weighted_score=25,
        )


def test_match_report_rejects_duplicate_or_missing_dimensions() -> None:
    duplicate = match_payload()
    duplicate["components"][1]["dimension"] = duplicate["components"][0]["dimension"]
    with pytest.raises(ValidationError, match="components must not repeat"):
        MatchReport.model_validate(duplicate)

    missing = match_payload()
    missing["components"].pop()
    with pytest.raises(ValidationError, match="dimension mismatch"):
        MatchReport.model_validate(missing)


def test_match_report_rejects_reweighted_components() -> None:
    payload = match_payload()
    payload["components"][0]["weight"] = 30
    payload["components"][0]["weighted_score"] = 18

    with pytest.raises(ValidationError, match="does not match MatchWeights value 35"):
        MatchReport.model_validate(payload)


def test_match_report_rejects_a_total_that_does_not_match_the_components() -> None:
    payload = match_payload()
    payload["total_score"] = 99

    with pytest.raises(ValidationError, match="must equal weighted component sum"):
        MatchReport.model_validate(payload)


def test_role_insights_reject_inconsistent_aggregates() -> None:
    with pytest.raises(ValidationError, match="by_seniority"):
        RoleInsights(
            role_family=RoleFamily.BACKEND,
            corpus_version="1.0.0",
            total=2,
            by_seniority={Seniority.JUNIOR: 1},
        )

    with pytest.raises(ValidationError, match="education_levels"):
        RoleInsights(
            role_family=RoleFamily.BACKEND,
            corpus_version="1.0.0",
            total=2,
            by_seniority={Seniority.JUNIOR: 2},
            education_levels={"bachelor": 1},
        )

    skill = SkillDemand(
        skill_id="python",
        name="Python",
        category=SkillCategory.LANGUAGE,
        count=3,
        share=0.5,
    )
    with pytest.raises(ValidationError, match="demand exceeds total"):
        RoleInsights(
            role_family=RoleFamily.BACKEND,
            corpus_version="1.0.0",
            total=2,
            top_required_skills=[skill],
        )


def test_role_insights_require_a_semantic_version() -> None:
    with pytest.raises(ValidationError):
        RoleInsights(
            role_family=RoleFamily.BACKEND,
            corpus_version="1.0",
            total=0,
        )

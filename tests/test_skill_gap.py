"""Deterministic multi-JD skill-gap engine."""

import json
from pathlib import Path

import pytest

from app.intelligence.scoring.skill_gap import SkillGapError, compute_skill_gap
from app.schemas.common import RoleFamily
from app.schemas.jd import JobDescription
from app.schemas.resume import ProjectEntry, ResumeParse, SkillMention
from app.schemas.skill_gap import EvidenceSource, RequirementScope, SkillStatus
from app.schemas.taxonomy import SkillCategory

FIXTURES = Path(__file__).parent / "fixtures"
BASE_JD = json.loads((FIXTURES / "jd_backend_mid.json").read_text(encoding="utf-8"))


def _jd(jd_id: str, required: list[str], preferred: list[str] | None = None) -> JobDescription:
    data = {**BASE_JD, "id": jd_id, "company": f"Company {jd_id}"}
    data["requirements"] = {
        **BASE_JD["requirements"],
        "required_skills": required,
        "preferred_skills": preferred or [],
    }
    return JobDescription.model_validate(data)


def _resume(skill_ids: list[str]) -> ResumeParse:
    return ResumeParse(
        filename="r.pdf",
        file_type="pdf",
        skills=[
            SkillMention(
                raw=skill_id,
                skill_id=skill_id,
                name=skill_id,
                category=SkillCategory.TOOL,
                source_section="skills",
            )
            for skill_id in skill_ids
        ],
    )


JDS = [
    _jd("jd_a", ["python", "postgresql", "docker"], ["redis"]),
    _jd("jd_b", ["python", "postgresql", "kubernetes"]),
    _jd("jd_c", ["python", "go"], ["docker"]),
    _jd("jd_d", ["java", "postgresql"]),
]


def _gap(skill_ids: list[str]):
    return compute_skill_gap(
        _resume(skill_ids), JDS, resume_id="res_1", role_family=RoleFamily.BACKEND
    )


def test_common_versus_specific_requirements_keep_their_sources() -> None:
    report = _gap(["python"])
    by_id = {skill.skill_id: skill for skill in report.skills}

    assert by_id["python"].scope is RequirementScope.COMMON
    assert by_id["python"].required_by == ["jd_a", "jd_b", "jd_c"]
    assert by_id["postgresql"].scope is RequirementScope.COMMON
    # Required by one of four postings: specific, never generalized.
    assert by_id["kubernetes"].scope is RequirementScope.SPECIFIC
    assert by_id["kubernetes"].required_by == ["jd_b"]
    assert by_id["redis"].scope is RequirementScope.PREFERRED_ONLY
    # Docker is required by jd_a and only preferred by jd_c.
    assert by_id["docker"].required_by == ["jd_a"]
    assert by_id["docker"].preferred_by == ["jd_c"]


def test_related_skills_are_adjacent_not_matched() -> None:
    report = _gap(["python", "docker"])
    by_id = {skill.skill_id: skill for skill in report.skills}

    assert by_id["docker"].status is SkillStatus.MATCHED
    assert by_id["kubernetes"].status is SkillStatus.ADJACENT
    assert by_id["kubernetes"].adjacent_to == ["docker"]
    assert "kubernetes" not in report.matched
    assert "kubernetes" in report.missing_specific


def test_coverage_numbers_are_exact() -> None:
    report = _gap(["python", "postgresql"])
    # Common = python, postgresql -> 2/2.
    assert report.common_required_coverage == 100.0
    # Required = python, postgresql, docker, kubernetes, go, java -> 2/6.
    assert report.required_coverage == pytest.approx(33.33)
    # Preferred-only = redis -> 0/1.
    assert report.preferred_coverage == 0.0
    coverage = {item.jd_id: item.required_coverage for item in report.per_jd}
    assert coverage == {
        "jd_a": pytest.approx(66.67),
        "jd_b": pytest.approx(66.67),
        "jd_c": 50.0,
        "jd_d": 50.0,
    }


def test_priority_orders_gaps_by_demand() -> None:
    report = _gap([])
    gaps = [skill.skill_id for skill in report.priority_gaps()]
    assert gaps[:2] == ["postgresql", "python"]  # both required by 3/4, tie broken by id
    assert gaps.index("docker") < gaps.index("redis")


def test_evidence_distinguishes_stated_and_project_skills() -> None:
    resume = _resume(["python"])
    resume.projects.append(ProjectEntry(name="Ledger API", skills=["postgresql"]))
    report = compute_skill_gap(resume, JDS, resume_id="res_1", role_family=RoleFamily.BACKEND)
    by_id = {skill.skill_id: skill for skill in report.skills}
    assert by_id["python"].evidence[0].source is EvidenceSource.STATED
    assert by_id["postgresql"].status is SkillStatus.MATCHED
    assert by_id["postgresql"].evidence[0].source is EvidenceSource.PROJECT
    assert by_id["postgresql"].evidence[0].detail == "Ledger API"


def test_duplicate_jds_are_counted_once_and_empty_input_fails() -> None:
    report = compute_skill_gap(
        _resume([]), [JDS[0], JDS[0]], resume_id="r", role_family=RoleFamily.BACKEND
    )
    assert report.target_jd_ids == ["jd_a"]
    with pytest.raises(SkillGapError):
        compute_skill_gap(_resume([]), [], resume_id="r", role_family=RoleFamily.BACKEND)


def test_unknown_skill_ids_are_logged_not_silently_dropped(caplog) -> None:
    jd = _jd("jd_x", ["python", "not_a_real_skill"])
    with caplog.at_level("WARNING"):
        report = compute_skill_gap(_resume([]), [jd], resume_id="r", role_family=RoleFamily.BACKEND)
    assert [skill.skill_id for skill in report.skills] == ["python"]
    assert "not_a_real_skill" in caplog.text

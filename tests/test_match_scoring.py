import json
from datetime import date
from pathlib import Path

from app.intelligence.scoring import score_match
from app.schemas import JobDescription, MatchReport, ResumeParse

FIXTURES = Path(__file__).parent / "fixtures"
AS_OF = date(2026, 11, 9)


def load_resume() -> ResumeParse:
    payload = json.loads((FIXTURES / "resume_parse_backend.json").read_text(encoding="utf-8"))
    return ResumeParse.model_validate(payload)


def load_jd() -> JobDescription:
    payload = json.loads((FIXTURES / "jd_backend_mid.json").read_text(encoding="utf-8"))
    return JobDescription.model_validate(payload)


def component_scores(report: MatchReport) -> dict[str, tuple[float, float]]:
    return {item.dimension.value: (item.score, item.weighted_score) for item in report.components}


def component_evidence(report: MatchReport, dimension: str) -> list[str]:
    return next(item.evidence for item in report.components if item.dimension.value == dimension)


def test_match_fixture_produces_fixed_dimension_and_total_scores() -> None:
    report = score_match(load_resume(), load_jd(), as_of=AS_OF)

    assert report.total_score == 45.73
    assert component_scores(report) == {
        "required_skills": (60.0, 21.0),
        "preferred_skills": (33.33, 3.33),
        "experience": (12.5, 2.5),
        "education": (100.0, 10.0),
        "project_relevance": (16.0, 2.4),
        "seniority": (65.0, 6.5),
    }
    assert report.resume_years_experience == 0.25
    assert report.matched_skills == ["python", "fastapi", "postgresql", "redis"]
    assert report.missing_required_skills == ["docker", "aws"]
    assert report.missing_preferred_skills == ["kubernetes", "ci_cd"]
    assert report.target_role_family.value == "backend"
    assert report.target_seniority.value == "mid"


def test_match_explains_strengths_and_gaps_deterministically() -> None:
    report = score_match(load_resume(), load_jd(), as_of=AS_OF)

    assert report.strengths == ["Education requirement met (bachelor)"]
    assert report.gaps == [
        "Missing required skills: docker, aws",
        "Missing preferred skills: kubernetes, ci_cd",
        "Experience gap: 0.25 years vs 2.00 years required",
        "Projects show limited target-skill evidence (1/5 required, 0/3 preferred)",
        "Seniority mismatch: resume looks junior, JD is mid",
    ]
    assert component_evidence(report, "required_skills") == [
        "Matched 3/5 required skills",
        "Matched required: python, fastapi, postgresql",
        "Missing required: docker, aws",
    ]
    assert component_evidence(report, "project_relevance") == [
        "Projects demonstrate 1/5 required and 0/3 preferred skills",
        "Project evidence: fastapi",
    ]


def test_match_is_reproducible_apart_from_the_timestamp() -> None:
    first = score_match(load_resume(), load_jd(), as_of=AS_OF)
    second = score_match(load_resume(), load_jd(), as_of=AS_OF)

    assert first.model_dump(exclude={"generated_at"}) == second.model_dump(exclude={"generated_at"})


def test_match_upgrades_the_education_dimension_when_the_degree_is_higher() -> None:
    resume = load_resume()
    resume.education[0].degree = "M.Tech"

    report = score_match(resume, load_jd(), as_of=AS_OF)

    assert component_scores(report)["education"] == (100.0, 10.0)
    assert "Education requirement met (master)" in report.strengths


def test_match_flags_a_missing_degree_and_a_higher_jd_requirement() -> None:
    resume = load_resume()
    resume.education.clear()
    jd = load_jd()
    jd.requirements.education_level = "master"

    report = score_match(resume, jd, as_of=AS_OF)

    assert component_scores(report)["education"] == (0.0, 0.0)
    assert "Education level could not be determined; JD asks for master" in report.gaps


def test_match_without_projects_scores_zero_for_project_relevance() -> None:
    resume = load_resume()
    resume.projects.clear()

    report = score_match(resume, load_jd(), as_of=AS_OF)

    assert component_scores(report)["project_relevance"] == (0.0, 0.0)
    assert "No projects were found to demonstrate target skills" in report.gaps
    assert report.total_score == 43.33

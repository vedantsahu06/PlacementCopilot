import pytest

from app.intelligence.jd.corpus import load_corpus
from app.intelligence.scoring import build_role_insights
from app.schemas import RoleFamily, Seniority, SkillCategory, WorkMode

CORPUS = load_corpus()


def test_backend_insights_aggregate_the_expected_eight_entries() -> None:
    insights = build_role_insights(RoleFamily.BACKEND, CORPUS)

    assert insights.role_family == RoleFamily.BACKEND
    assert insights.corpus_version == "1.0.0"
    assert insights.total == 8
    assert insights.by_seniority == {
        Seniority.JUNIOR: 2,
        Seniority.MID: 4,
        Seniority.SENIOR: 2,
    }
    assert sum(insights.education_levels.values()) == 8
    assert sum(insights.experience_requirements.values()) == 8
    assert sum(insights.locations.values()) == 8
    assert sum(insights.work_modes.values()) == 8
    assert insights.work_modes == {WorkMode.REMOTE: 8}


def test_backend_insights_rank_skill_demand_and_expose_shares() -> None:
    insights = build_role_insights(RoleFamily.BACKEND, CORPUS)

    assert [skill.skill_id for skill in insights.top_required_skills[:3]] == [
        "aws",
        "communication",
        "debugging",
    ]
    for skill in insights.top_required_skills:
        assert skill.required_count > 0
        assert skill.count == skill.required_count + skill.preferred_count
        assert skill.share == round(skill.count / insights.total, 4)
        assert skill.category in SkillCategory

    assert [skill.skill_id for skill in insights.top_preferred_skills[:3]] == [
        "data_structures",
        "algorithms",
        "artificial_intelligence",
    ]
    for skill in insights.top_preferred_skills:
        assert skill.preferred_count > 0
        assert skill.count == skill.required_count + skill.preferred_count

    required_counts = [skill.required_count for skill in insights.top_required_skills]
    assert required_counts == sorted(required_counts, reverse=True)


def test_every_role_family_has_complete_aggregates() -> None:
    for family in RoleFamily:
        insights = build_role_insights(family, CORPUS)

        assert insights.total == 8
        assert sum(insights.by_seniority.values()) == 8
        assert sum(insights.education_levels.values()) == 8
        assert sum(insights.experience_requirements.values()) == 8
        assert sum(insights.locations.values()) == 8
        assert sum(insights.work_modes.values()) == 8
        assert insights.top_required_skills


def test_role_insights_are_reproducible_apart_from_the_timestamp() -> None:
    first = build_role_insights(RoleFamily.BACKEND, CORPUS)
    second = build_role_insights(RoleFamily.BACKEND, CORPUS)

    assert first.model_dump(exclude={"generated_at"}) == second.model_dump(exclude={"generated_at"})


def test_role_insights_respect_top_n() -> None:
    insights = build_role_insights(RoleFamily.BACKEND, CORPUS, top_n=3)

    assert len(insights.top_required_skills) == 3
    assert len(insights.top_preferred_skills) == 3

    with pytest.raises(ValueError, match="top_n"):
        build_role_insights(RoleFamily.BACKEND, CORPUS, top_n=0)


def test_role_insights_reject_an_unknown_or_empty_family() -> None:
    with pytest.raises(ValueError, match="no corpus entries"):
        build_role_insights(RoleFamily.BACKEND, [])


def test_role_insights_reject_mixed_corpus_versions() -> None:
    entries = list(CORPUS)
    index = next(
        index for index, entry in enumerate(entries) if entry.role_family == RoleFamily.BACKEND
    )
    entries[index] = entries[index].model_copy(update={"corpus_version": "2.0.0"})

    with pytest.raises(ValueError, match="mixed corpus versions"):
        build_role_insights(RoleFamily.BACKEND, entries)

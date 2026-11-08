from collections import Counter

import pytest

from app.intelligence.taxonomy import Taxonomy, get_taxonomy
from app.schemas.taxonomy import SkillCategory, SkillDefinition, TaxonomyDocument


@pytest.fixture(scope="module")
def taxonomy() -> Taxonomy:
    return get_taxonomy()


def test_taxonomy_size_and_category_coverage(taxonomy: Taxonomy) -> None:
    assert 200 <= len(taxonomy.skills) <= 250
    counts = Counter(skill.category for skill in taxonomy.skills)
    assert len(counts) == len(SkillCategory) == 16
    assert all(count > 0 for count in counts.values())


def test_ids_names_and_related_links_are_integrity_checked(taxonomy: Taxonomy) -> None:
    ids = [skill.id for skill in taxonomy.skills]
    names = [skill.name.casefold() for skill in taxonomy.skills]
    assert len(ids) == len(set(ids))
    assert len(names) == len(set(names))
    for skill in taxonomy.skills:
        for related in skill.related:
            assert related in taxonomy.by_id


def test_required_ambiguities_resolve_by_longest_token(taxonomy: Taxonomy) -> None:
    text = "C, C++, C#, Java, JavaScript, React, React Native, Node.js, CI/CD, Postgres, K8s, Go, R"
    assert [match.skill_id for match in taxonomy.match(text)] == [
        "c",
        "cpp",
        "csharp",
        "java",
        "javascript",
        "react",
        "react_native",
        "nodejs",
        "ci_cd",
        "postgresql",
        "kubernetes",
        "go",
        "r",
    ]


def test_language_names_do_not_match_inside_each_other(taxonomy: Taxonomy) -> None:
    assert taxonomy.skill_ids("C++17") == ["cpp"]
    assert taxonomy.skill_ids("C#") == ["csharp"]
    assert taxonomy.skill_ids("C programming") == ["c"]
    assert taxonomy.skill_ids("JavaScript") == ["javascript"]
    assert taxonomy.skill_ids("Java") == ["java"]
    assert taxonomy.skill_ids("React Native") == ["react_native"]
    assert taxonomy.skill_ids("React") == ["react"]


def test_case_sensitive_go_and_r_do_not_match_common_words(taxonomy: Taxonomy) -> None:
    assert taxonomy.skill_ids("Go") == ["go"]
    assert taxonomy.skill_ids("Golang") == ["go"]
    assert taxonomy.skill_ids("golang") == ["go"]
    assert taxonomy.skill_ids("go to market with google") == []
    assert taxonomy.skill_ids("Google") == []

    assert taxonomy.skill_ids("R") == ["r"]
    assert taxonomy.skill_ids("R programming") == ["r"]
    assert taxonomy.skill_ids("r") == []
    assert taxonomy.skill_ids("REST") == ["rest"]
    assert taxonomy.skill_ids("REST APIs") == ["rest"]


def test_matches_record_offsets_and_unique_ids(taxonomy: Taxonomy) -> None:
    text = "Python and python, then PYTHON."
    matches = taxonomy.match(text)
    assert len(matches) == 3
    assert {match.skill_id for match in matches} == {"python"}
    for match in matches:
        assert text[match.start : match.end].casefold() == "python"
    assert taxonomy.skill_ids(text) == ["python"]

    mentions = taxonomy.mentions("FastAPI and PostgreSQL", source_section="experience")
    assert [mention.skill_id for mention in mentions] == ["fastapi", "postgresql"]
    assert all(mention.source_section == "experience" for mention in mentions)
    assert all(mention.start is not None and mention.end is not None for mention in mentions)


def test_unknown_related_ids_are_rejected() -> None:
    skill = SkillDefinition(id="alpha", name="Alpha", category="tool", related=["missing"])
    document = TaxonomyDocument(
        version="1.0.0",
        updated_at="2026-11-09",
        skills=[skill],
    )
    with pytest.raises(ValueError, match="unknown related ids"):
        Taxonomy(document)


def test_cross_skill_alias_collisions_are_rejected() -> None:
    first = SkillDefinition(id="alpha", name="Alpha", category="tool", aliases=["Shared"])
    second = SkillDefinition(id="beta", name="Beta", category="tool", aliases=["shared"])
    document = TaxonomyDocument(
        version="1.0.0",
        updated_at="2026-11-09",
        skills=[first, second],
    )
    with pytest.raises(ValueError, match="is shared by"):
        Taxonomy(document)

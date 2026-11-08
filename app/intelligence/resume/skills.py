"""Collect canonical skill mentions and flag taxonomy gaps in the skills section."""

import re

from app.intelligence.resume.constants import SKILL_GROUP_LABELS
from app.intelligence.resume.normalization import normalize_heading
from app.intelligence.resume.sections import DetectedSections
from app.intelligence.taxonomy import Taxonomy
from app.schemas.common import ResumeSection
from app.schemas.resume import ParseWarning, SkillMention


def collect_skills(
    sections: DetectedSections, taxonomy: Taxonomy
) -> tuple[list[SkillMention], list[ParseWarning]]:
    mentions: list[SkillMention] = []
    seen: set[str] = set()

    sources: list[tuple[str, list[str]]] = [("header", sections.prelude)]
    sources.extend((section.value, lines) for section, lines in sections.sections.items())
    for source, lines in sources:
        for match in taxonomy.match("\n".join(lines)):
            if match.skill_id in seen:
                continue
            seen.add(match.skill_id)
            mentions.append(match.to_mention(source))

    warnings = _unknown_skill_warnings(sections.lines(ResumeSection.SKILLS), taxonomy)
    return mentions, warnings


def _unknown_skill_warnings(lines: list[str], taxonomy: Taxonomy) -> list[ParseWarning]:
    unknown: list[str] = []
    seen: set[str] = set()
    for line in lines:
        content = line
        if ":" in line:
            prefix, remainder = line.split(":", 1)
            if normalize_heading(prefix) in SKILL_GROUP_LABELS:
                content = remainder
        for raw_token in re.split(r"[,;|·•]", content):
            token = raw_token.strip(" .-\t")
            if not token:
                continue
            first, _, remainder = token.partition(" ")
            if first.casefold() in SKILL_GROUP_LABELS:
                token = remainder.strip()
            if not token or token.casefold() in SKILL_GROUP_LABELS:
                continue
            if len(re.sub(r"[^A-Za-z+#]", "", token)) < 2:
                continue
            if taxonomy.match(token):
                continue
            if token.casefold() in seen:
                continue
            seen.add(token.casefold())
            unknown.append(token)

    if len(unknown) < 3:
        return []
    sample = ", ".join(unknown[:8])
    return [
        ParseWarning(
            code="UNKNOWN_SKILLS",
            message=f"Skills not present in the taxonomy: {sample}",
        )
    ]

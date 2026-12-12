"""Personalized learning roadmap.

Deterministic planning decides *what* and *when*:
  1. Candidates = skill-gap entries that are not matched. Common requirements first,
     then company-specific ones, then preferred-only skills.
  2. Effort per skill comes from its taxonomy category, discounted when the candidate
     already has a related ("adjacent") skill.
  3. Skills are ordered by stage (languages, then frameworks/databases/tools, then
     cloud/devops, then concepts), then by demand priority.
  4. Skills that do not fit in the available hours are deferred, not squeezed in.
  5. Soft skills are listed separately: they are practised, not studied for weeks.

Gemini only writes the learning content (objectives, topics, tasks, mini project,
completion criteria) for exactly the planned skills.
"""

import math
from dataclasses import dataclass

from app.intelligence.generation.llm import StructuredLLM, untrusted
from app.intelligence.taxonomy import Taxonomy, get_taxonomy
from app.schemas.career import Milestone, Roadmap, RoadmapDraft, RoadmapItem
from app.schemas.resume import ResumeParse
from app.schemas.skill_gap import RequirementScope, SkillDemand, SkillGapReport, SkillStatus
from app.schemas.taxonomy import SkillCategory
from app.services.learning_resources import resources_for

# Typical focused hours to reach "can use it in a project and discuss it in interviews".
EFFORT_HOURS: dict[SkillCategory, float] = {
    SkillCategory.LANGUAGE: 30,
    SkillCategory.FRAMEWORK: 20,
    SkillCategory.LIBRARY: 10,
    SkillCategory.DATABASE: 15,
    SkillCategory.CLOUD: 20,
    SkillCategory.DEVOPS: 15,
    SkillCategory.DATA: 18,
    SkillCategory.AI_ML: 25,
    SkillCategory.MOBILE: 25,
    SkillCategory.TESTING: 10,
    SkillCategory.SECURITY: 18,
    SkillCategory.EMBEDDED: 25,
    SkillCategory.NETWORKING: 15,
    SkillCategory.TOOL: 6,
    SkillCategory.CONCEPT: 15,
    SkillCategory.SOFT_SKILL: 6,
}
ADJACENT_DISCOUNT = 0.6

_STAGE: dict[SkillCategory, int] = {
    SkillCategory.LANGUAGE: 0,
    SkillCategory.DATABASE: 1,
    SkillCategory.FRAMEWORK: 1,
    SkillCategory.LIBRARY: 1,
    SkillCategory.DATA: 1,
    SkillCategory.AI_ML: 1,
    SkillCategory.MOBILE: 1,
    SkillCategory.EMBEDDED: 1,
    SkillCategory.NETWORKING: 1,
    SkillCategory.TOOL: 1,
    SkillCategory.TESTING: 2,
    SkillCategory.SECURITY: 2,
    SkillCategory.CLOUD: 2,
    SkillCategory.DEVOPS: 2,
    SkillCategory.CONCEPT: 3,
    SkillCategory.SOFT_SKILL: 3,
}
_SCOPE_RANK = {
    RequirementScope.COMMON: 0,
    RequirementScope.SPECIFIC: 1,
    RequirementScope.PREFERRED_ONLY: 2,
}


class RoadmapError(ValueError):
    """The roadmap cannot be planned from the supplied inputs."""


@dataclass(frozen=True)
class PlannedSkill:
    demand: SkillDemand
    hours: float
    stage: int


@dataclass(frozen=True)
class RoadmapPlan:
    skills: list[PlannedSkill]
    deferred: list[str]
    weeks: int
    hours_per_week: float
    # Soft skills are practised through projects and mock interviews, not study weeks.
    soft_skills: list[str]


def plan_roadmap(
    gap: SkillGapReport,
    *,
    weeks: int,
    hours_per_week: float,
    max_skills: int = 8,
    include_preferred: bool = False,
) -> RoadmapPlan:
    if weeks < 1 or hours_per_week <= 0:
        raise RoadmapError("weeks and hours_per_week must be positive")

    open_gaps = [
        demand
        for demand in gap.skills
        if demand.status is not SkillStatus.MATCHED
        and (include_preferred or demand.scope is not RequirementScope.PREFERRED_ONLY)
    ]
    soft_skills = [d.skill_id for d in open_gaps if d.category is SkillCategory.SOFT_SKILL]
    candidates = [d for d in open_gaps if d.category is not SkillCategory.SOFT_SKILL]
    if not candidates:
        raise RoadmapError(
            "No skill gaps to plan for: the resume already covers the target requirements."
        )
    candidates.sort(key=lambda d: (_SCOPE_RANK[d.scope], -d.priority, d.skill_id))

    budget = weeks * hours_per_week
    chosen: list[PlannedSkill] = []
    deferred: list[str] = []
    used = 0.0
    for demand in candidates:
        hours = EFFORT_HOURS[demand.category] * (
            ADJACENT_DISCOUNT if demand.status is SkillStatus.ADJACENT else 1.0
        )
        if len(chosen) < max_skills and used + hours <= budget:
            chosen.append(PlannedSkill(demand, round(hours, 1), _STAGE[demand.category]))
            used += hours
        else:
            deferred.append(demand.skill_id)
    if not chosen:
        raise RoadmapError(
            f"{budget:.0f} hours is not enough for the highest-priority gap "
            f"({candidates[0].name}); increase weeks or hours per week."
        )

    # Learning order: stage first, then demand. Selection above was by demand only.
    chosen.sort(key=lambda p: (p.stage, _SCOPE_RANK[p.demand.scope], -p.demand.priority))
    return RoadmapPlan(chosen, deferred, weeks, hours_per_week, soft_skills)


def schedule(plan: RoadmapPlan) -> list[tuple[PlannedSkill, int, int]]:
    """Assign consecutive week ranges by cumulative hours."""

    result: list[tuple[PlannedSkill, int, int]] = []
    elapsed = 0.0
    for planned in plan.skills:
        start_week = math.floor(elapsed / plan.hours_per_week) + 1
        elapsed += planned.hours
        end_week = max(start_week, math.ceil(elapsed / plan.hours_per_week))
        result.append((planned, start_week, min(end_week, plan.weeks)))
    return result


_SYSTEM = (
    "You are a senior engineering mentor writing a practical learning plan for a "
    "placement candidate. The skills, their order, and their time budgets are already "
    "decided; write content only for the listed skill IDs, in any order. Be concrete "
    "and hands-on. Mini projects must be achievable within the stated hours and should "
    "extend the candidate's existing projects where that is natural. Do not recommend "
    "paid courses or invent URLs."
)


async def generate_roadmap(
    llm: StructuredLLM,
    resume: ResumeParse,
    gap: SkillGapReport,
    *,
    weeks: int,
    hours_per_week: float,
    max_skills: int = 8,
    taxonomy: Taxonomy | None = None,
) -> Roadmap:
    taxonomy = taxonomy or get_taxonomy()
    plan = plan_roadmap(gap, weeks=weeks, hours_per_week=hours_per_week, max_skills=max_skills)
    scheduled = schedule(plan)

    lines = []
    for planned, start, end in scheduled:
        d = planned.demand
        adjacent = f"; already knows related: {', '.join(d.adjacent_to)}" if d.adjacent_to else ""
        lines.append(
            f"- {d.skill_id} ({d.name}, {d.category.value}): weeks {start}-{end}, "
            f"{planned.hours:g} hours; required by {len(d.required_by)} of "
            f"{len(gap.target_jd_ids)} target postings{adjacent}"
        )
    projects = "; ".join(p.name for p in resume.projects) or "none listed"
    known = ", ".join(sorted({m.skill_id for m in resume.skills})) or "none"
    user = (
        f"Target role family: {gap.role_family.value}"
        f"{f' ({gap.seniority.value})' if gap.seniority else ''}.\n"
        f"Plan: {weeks} weeks at {hours_per_week:g} hours/week.\n"
        f"Skills to cover:\n" + "\n".join(lines) + "\n\n"
        f"Candidate's existing skill IDs: {known}\n"
        + untrusted("resume", f"Projects: {projects}", limit=1500)
    )
    draft = await llm.generate(RoadmapDraft, _SYSTEM, user)

    content = {item.skill_id: item for item in draft.items}
    items: list[RoadmapItem] = []
    for order, (planned, start, end) in enumerate(scheduled, start=1):
        d = planned.demand
        written = content.get(d.skill_id)
        reason = (
            f"Required by {len(d.required_by)} of {len(gap.target_jd_ids)} target postings"
            if d.required_by
            else f"Preferred by {len(d.preferred_by)} of {len(gap.target_jd_ids)} postings"
        )
        if d.adjacent_to:
            reason += f"; builds on your {', '.join(_names(taxonomy, d.adjacent_to))}"
        items.append(
            RoadmapItem(
                skill_id=d.skill_id,
                name=d.name,
                order=order,
                start_week=start,
                end_week=end,
                hours=planned.hours,
                reason=reason,
                builds_on=d.adjacent_to,
                objectives=written.objectives if written else [],
                topics=written.topics if written else [],
                practice_tasks=written.practice_tasks if written else [],
                mini_project=written.mini_project if written else None,
                completion_criteria=written.completion_criteria if written else [],
                resources=resources_for(d.skill_id),
            )
        )

    return Roadmap(
        resume_id=gap.resume_id,
        skill_gap_id=gap.report_id,
        role_family=gap.role_family,
        seniority=gap.seniority,
        weeks=weeks,
        hours_per_week=hours_per_week,
        summary=draft.summary,
        items=items,
        milestones=_milestones(items),
        deferred_skill_ids=plan.deferred,
        soft_skill_ids=plan.soft_skills,
    )


def missing_content(roadmap: Roadmap) -> list[str]:
    """Planned skills for which the model wrote no content."""

    return [item.skill_id for item in roadmap.items if not item.topics]


def _milestones(items: list[RoadmapItem]) -> list[Milestone]:
    by_week: dict[int, list[RoadmapItem]] = {}
    for item in items:
        by_week.setdefault(item.end_week, []).append(item)
    return [
        Milestone(
            week=week,
            title="Complete " + ", ".join(item.name for item in group),
            skill_ids=[item.skill_id for item in group],
        )
        for week, group in sorted(by_week.items())
    ]


def _names(taxonomy: Taxonomy, skill_ids: list[str]) -> list[str]:
    names = []
    for skill_id in skill_ids:
        try:
            names.append(taxonomy.get(skill_id).name)
        except KeyError:
            names.append(skill_id)
    return names

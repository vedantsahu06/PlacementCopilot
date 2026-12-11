"""Typed agent tools over the deterministic Phase 1 workspace services.

Every tool is a thin adapter: validate arguments, call the shared service, and return a
compact summary plus a small data payload. Scores and parses are never recomputed here.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import Field

from app.graph.corrections import CorrectionDrafter, CorrectionDraftError
from app.intelligence.taxonomy import get_taxonomy
from app.schemas.agent import (
    AgentAction,
    AgentContactPatch,
    AgentCorrectionDraft,
)
from app.schemas.api import ResumeCorrections
from app.schemas.ats import ATSReport
from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority
from app.schemas.match import MatchReport
from app.services import workspace
from app.services.storage import WorkspaceStore


class AgentToolError(Exception):
    """A tool could not complete its action."""


class NoCorrectionChanges(AgentToolError):
    """The correction draft produced no actual change."""


class ReviewResumeArgs(SchemaModel):
    resume_id: NonEmptyStr


class RoleInsightsArgs(SchemaModel):
    role_family: RoleFamily | None = None
    seniority: Seniority | None = None
    top_n: int = Field(default=8, ge=1, le=20)


class AtsScoreArgs(SchemaModel):
    resume_id: NonEmptyStr
    role_family: RoleFamily
    seniority: Seniority | None = None
    jd_id: NonEmptyStr | None = None


class MatchArgs(SchemaModel):
    resume_id: NonEmptyStr
    jd_id: NonEmptyStr


class DraftCorrectionsArgs(SchemaModel):
    resume_id: NonEmptyStr
    instruction: NonEmptyStr


class ApplyCorrectionsArgs(SchemaModel):
    resume_id: NonEmptyStr
    corrections: dict[str, Any]


@dataclass(frozen=True)
class AgentTools:
    """The fixed tool registry used by the supervisor."""

    tools: dict[AgentAction, BaseTool]

    async def invoke(self, action: AgentAction, args: dict[str, Any]) -> dict[str, Any]:
        tool = self.tools.get(action)
        if tool is None:
            raise AgentToolError(f"unsupported agent action {action.value!r}")
        result = await tool.ainvoke(args)
        if not isinstance(result, dict):
            raise AgentToolError(f"tool {action.value!r} returned an invalid payload")
        return result


def build_tools(
    store: WorkspaceStore,
    drafter: CorrectionDrafter | None,
) -> AgentTools:
    async def review_resume(resume_id: str) -> dict[str, Any]:
        bundle = await workspace.get_resume_bundle(store, resume_id)
        parse = bundle.parse
        warnings = [warning.code for warning in parse.warnings]
        skills = [skill.skill_id for skill in parse.skills]
        data = {
            "resume_id": bundle.resume.resume_id,
            "filename": bundle.resume.filename,
            "parse_version": bundle.parse_version,
            "contact": {
                "name": parse.contact.name,
                "email": parse.contact.email,
                "phone": parse.contact.phone,
                "location": parse.contact.location,
            },
            "summary_present": bool(parse.summary),
            "confidence": parse.confidence,
            "needs_review": parse.needs_review,
            "warnings": warnings,
            "counts": {
                "education": len(parse.education),
                "experience": len(parse.experience),
                "projects": len(parse.projects),
                "certifications": len(parse.certifications),
                "achievements": len(parse.achievements),
                "skills": len(parse.skills),
            },
            "skill_ids": skills,
        }
        summary = (
            f"Parsed {bundle.resume.filename}: confidence {parse.confidence:.2f}, "
            f"{len(parse.skills)} skills, {len(warnings)} warnings, "
            f"needs review {parse.needs_review}."
        )
        return {"summary": summary, "data": data}

    async def role_insights(
        role_family: RoleFamily | None = None,
        seniority: Seniority | None = None,
        top_n: int = 8,
    ) -> dict[str, Any]:
        if role_family is None:
            roles = workspace.list_roles()
            data: dict[str, Any] = {"roles": [role.model_dump(mode="json") for role in roles]}
            labels = ", ".join(role.label for role in roles)
            return {
                "summary": f"{len(roles)} role families available: {labels}.",
                "data": data,
            }

        insights = workspace.get_family_insights(role_family, top_n=top_n)
        jobs = workspace.list_family_jobs(role_family, seniority)
        role_label = next(
            (role.label for role in workspace.list_roles() if role.role_family == role_family),
            role_family.value,
        )
        top_skills = ", ".join(skill.name for skill in insights.top_required_skills[:5])
        data = {
            "insights": insights.model_dump(mode="json"),
            "jobs": [
                {
                    "id": job.id,
                    "company": job.company,
                    "role": job.role,
                    "seniority": job.seniority.value,
                    "location": job.location,
                    "work_mode": job.work_mode.value,
                    "required_skills": job.required_skills[:10],
                    "min_years_experience": job.min_years_experience,
                }
                for job in jobs
            ],
        }
        summary = (
            f"{role_label}: {insights.total} jobs. "
            f"Top required skills: {top_skills or 'none listed'}."
        )
        return {"summary": summary, "data": data}

    async def score_ats(
        resume_id: str,
        role_family: RoleFamily,
        seniority: Seniority | None = None,
        jd_id: str | None = None,
    ) -> dict[str, Any]:
        report = await workspace.run_ats(
            store,
            resume_id,
            role_family,
            seniority=seniority,
            jd_id=jd_id,
        )
        data = _compact_ats(report)
        return {"summary": _ats_summary(report), "data": data}

    async def score_match(resume_id: str, jd_id: str) -> dict[str, Any]:
        report = await workspace.run_match(store, resume_id, jd_id)
        return {"summary": _match_summary(report), "data": _compact_match(report)}

    async def draft_corrections(resume_id: str, instruction: str) -> dict[str, Any]:
        if drafter is None:
            raise CorrectionDraftError(
                "Correction drafting needs Gemini. Use the Review screen for manual edits."
            )
        bundle = await workspace.get_resume_bundle(store, resume_id)
        draft = await drafter.draft(bundle.parse, instruction)
        payload = _corrections_from_draft(bundle, draft)
        return {
            "summary": _draft_summary(payload["diff"]),
            "data": {
                "resume_id": resume_id,
                "corrections": payload["corrections"],
                "diff": payload["diff"],
                "explanation": draft.explanation,
            },
        }

    async def apply_corrections(
        resume_id: str,
        corrections: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            parsed = ResumeCorrections.model_validate(corrections)
        except Exception as exc:  # Pydantic detail is surfaced by the API layer
            raise AgentToolError(f"invalid correction payload: {exc}") from exc

        bundle = await workspace.apply_resume_corrections(store, resume_id, parsed)
        data = {
            "resume_id": bundle.resume.resume_id,
            "parse_version": bundle.parse_version,
            "needs_review": bundle.parse.needs_review,
            "email": bundle.parse.contact.email,
            "skills": [skill.skill_id for skill in bundle.parse.skills],
        }
        return {
            "summary": f"Applied corrections as parse v{bundle.parse_version}.",
            "data": data,
        }

    tools: dict[AgentAction, BaseTool] = {
        AgentAction.REVIEW_RESUME: _tool(
            "review_resume",
            "Review the stored deterministic parse of a resume. Read-only.",
            ReviewResumeArgs,
            review_resume,
        ),
        AgentAction.ROLE_INSIGHTS: _tool(
            "role_insights",
            "List role families or return market insights and corpus jobs for one family.",
            RoleInsightsArgs,
            role_insights,
        ),
        AgentAction.ATS_SCORE: _tool(
            "ats_score",
            "Run and persist a deterministic ATS report for a stored resume and role.",
            AtsScoreArgs,
            score_ats,
        ),
        AgentAction.MATCH_JOB: _tool(
            "match_job",
            "Run and persist a deterministic match report for one stored resume and job.",
            MatchArgs,
            score_match,
        ),
        AgentAction.DRAFT_CORRECTIONS: _tool(
            "draft_corrections",
            "Draft contact, summary, or skill corrections. Writes nothing.",
            DraftCorrectionsArgs,
            draft_corrections,
        ),
        AgentAction.APPLY_CORRECTIONS: _tool(
            "apply_corrections",
            "Apply an approved correction payload as a new resume parse version.",
            ApplyCorrectionsArgs,
            apply_corrections,
        ),
    }
    return AgentTools(tools=tools)


def _tool(
    name: str,
    description: str,
    args_schema: type[SchemaModel],
    coroutine: Callable[..., Awaitable[dict[str, Any]]],
) -> BaseTool:
    return StructuredTool.from_function(
        name=name,
        description=description,
        args_schema=args_schema,
        coroutine=coroutine,
    )


def _compact_ats(report: ATSReport) -> dict[str, Any]:
    ordered = sorted(report.components, key=lambda item: item.score)
    return {
        "report_id": report.report_id,
        "total_score": report.total_score,
        "target_role_family": report.target_role_family.value,
        "target_jd_ids": report.target_jd_ids,
        "components": [
            {
                "component": item.component.value,
                "weight": item.weight,
                "score": item.score,
                "weighted_score": item.weighted_score,
            }
            for item in report.components
        ],
        "strongest": ordered[-1].component.value if ordered else None,
        "weakest": ordered[0].component.value if ordered else None,
        "keyword_matches": report.keyword_matches,
        "missing_keywords": report.missing_keywords,
    }


def _compact_match(report: MatchReport) -> dict[str, Any]:
    return {
        "report_id": report.report_id,
        "total_score": report.total_score,
        "target_jd_id": report.target_jd_id,
        "target_role_family": report.target_role_family.value,
        "target_seniority": report.target_seniority.value,
        "components": [
            {
                "dimension": item.dimension.value,
                "weight": item.weight,
                "score": item.score,
                "weighted_score": item.weighted_score,
            }
            for item in report.components
        ],
        "matched_skills": report.matched_skills,
        "missing_required_skills": report.missing_required_skills,
        "missing_preferred_skills": report.missing_preferred_skills,
        "strengths": report.strengths,
        "gaps": report.gaps,
        "resume_years_experience": report.resume_years_experience,
    }


def _ats_summary(report: ATSReport) -> str:
    ordered = sorted(report.components, key=lambda item: item.score)
    parts = [f"ATS score {report.total_score:.2f} for {report.target_role_family.value}"]
    if ordered:
        parts.append(f"strongest {ordered[-1].component.value.replace('_', ' ')}")
        parts.append(f"weakest {ordered[0].component.value.replace('_', ' ')}")
    if report.missing_keywords:
        parts.append(f"missing keywords: {', '.join(report.missing_keywords[:8])}")
    return ". ".join(parts) + "."


def _match_summary(report: MatchReport) -> str:
    parts = [
        f"Match score {report.total_score:.2f} for {report.target_jd_id} "
        f"({report.target_seniority.value})"
    ]
    if report.strengths:
        parts.append(f"strengths: {', '.join(report.strengths[:3])}")
    if report.gaps:
        parts.append(f"gaps: {', '.join(report.gaps[:3])}")
    return ". ".join(parts) + "."


def _draft_summary(diff: dict[str, Any]) -> str:
    changes: list[str] = []
    contact = diff.get("contact") or {}
    if contact:
        changes.append(f"{len(contact)} contact field(s)")
    if "summary" in diff:
        changes.append("the summary")
    skills = diff.get("skills") or {}
    added = skills.get("added") or []
    removed = skills.get("removed") or []
    if added:
        changes.append(f"{len(added)} skill addition(s)")
    if removed:
        changes.append(f"{len(removed)} skill removal(s)")
    detail = ", ".join(changes) if changes else "no actual changes"
    return f"Drafted {detail}. No changes have been saved."


def _corrections_from_draft(bundle: Any, draft: AgentCorrectionDraft) -> dict[str, Any]:
    parse = bundle.parse
    taxonomy = get_taxonomy()
    data: dict[str, Any] = {}
    diff: dict[str, Any] = {}

    contact_patch: AgentContactPatch | None = draft.contact
    if contact_patch is not None:
        supplied = contact_patch.model_dump(exclude_unset=True, exclude_none=True)
        contact_values: dict[str, Any] = {}
        contact_diff: dict[str, Any] = {}
        for field, value in supplied.items():
            current = getattr(parse.contact, field)
            if current != value:
                contact_values[field] = value
                contact_diff[field] = {"from": current, "to": value}
        if contact_diff:
            # The payload carries plain values; the diff is only for the human reviewer.
            data["contact"] = contact_values
            diff["contact"] = contact_diff

    if draft.summary is not None:
        new_summary = draft.summary.strip() or None
        if new_summary != parse.summary:
            data["summary"] = new_summary
            diff["summary"] = {"from": parse.summary, "to": new_summary}

    current_skills = [skill.skill_id for skill in parse.skills]
    if draft.add_skill_ids or draft.remove_skill_ids:
        for skill_id in [*draft.add_skill_ids, *draft.remove_skill_ids]:
            try:
                taxonomy.get(skill_id)
            except KeyError as exc:
                raise CorrectionDraftError(f"unknown skill id {skill_id!r}") from exc

        removed = [skill_id for skill_id in draft.remove_skill_ids if skill_id in current_skills]
        added = [skill_id for skill_id in draft.add_skill_ids if skill_id not in current_skills]
        final_skills = [skill_id for skill_id in current_skills if skill_id not in removed]
        final_skills.extend(skill_id for skill_id in added if skill_id not in final_skills)
        if added or removed:
            data["skill_ids"] = final_skills
            diff["skills"] = {
                "added": added,
                "removed": removed,
                "final": final_skills,
            }

    if not data:
        raise NoCorrectionChanges(
            draft.explanation or "No changes were detected. Try naming the field and the new value."
        )

    data["mark_reviewed"] = True
    return {
        "corrections": data,
        "diff": diff,
    }

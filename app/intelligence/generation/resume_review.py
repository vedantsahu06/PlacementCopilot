"""Qualitative resume feedback and bullet rewrites, with anti-fabrication guards.

Feedback:
  * the numeric ATS score and skill coverage are copied from deterministic reports;
    the model never produces a score;
  * a recommendation may only reference skills that are actually gaps;
  * a strength may not name a taxonomy skill the resume does not contain.

Bullet rewrites (deterministic checks; a failing rewrite is rejected, not repaired):
  * no new numbers: every number in the rewrite must appear in the original bullet.
    Missing outcomes use placeholders such as ``[X%]`` or ``[N users]``;
  * no new skills: every taxonomy skill in the rewrite must already be on the resume;
  * the rewrite must differ from the original and stay under 45 words.
"""

import re

from app.intelligence.generation.llm import StructuredLLM, untrusted
from app.intelligence.resume.blocks import make_bullet
from app.intelligence.scoring.common import resume_skill_ids
from app.intelligence.taxonomy import Taxonomy, get_taxonomy
from app.schemas.ats import ATSReport
from app.schemas.career import (
    BulletRef,
    BulletRewrite,
    BulletRewriteSetDraft,
    BulletSection,
    RejectedRewrite,
    ResumeFeedback,
    ResumeFeedbackDraft,
)
from app.schemas.resume import ResumeBullet, ResumeParse
from app.schemas.skill_gap import SkillGapReport, SkillStatus

MAX_REWRITE_WORDS = 45
_STALE = "The resume changed since these rewrites were proposed. Generate them again."
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_PLACEHOLDER = re.compile(r"\[[^\]]{1,24}\]")

_SYSTEM_FEEDBACK = (
    "You are a placement mentor reviewing a resume against a target role. You receive "
    "deterministic scores and skill-gap results; treat them as ground truth and do not "
    "contradict them or produce your own score. Be specific: cite resume sections, "
    "projects, and named skills. Strengths must be supported by the resume. "
    "Recommendations must be actionable and may reference only the listed gap skill IDs."
)

_SYSTEM_REWRITE = (
    "You improve resume bullet points. Rules: start with a strong action verb; keep the "
    "same facts; never invent numbers, metrics, technologies, employers, or outcomes. "
    "If a measurable outcome is missing, insert a short placeholder in square brackets, "
    "for example [X%] or [N users], for the candidate to fill in. Keep each rewrite under "
    "40 words. Return one rewrite per ref_id you were given."
)


class ResumeReviewError(ValueError):
    """The request cannot be served (for example, there are no bullets to improve)."""


# --- feedback ----------------------------------------------------------------------


async def generate_feedback(
    llm: StructuredLLM,
    resume: ResumeParse,
    ats: ATSReport,
    gap: SkillGapReport,
    *,
    taxonomy: Taxonomy | None = None,
) -> ResumeFeedback:
    taxonomy = taxonomy or get_taxonomy()
    owned = set(resume_skill_ids(resume))
    gap_ids = {d.skill_id for d in gap.skills if d.status is not SkillStatus.MATCHED}

    components = ", ".join(f"{c.component.value}={c.score:.0f}/100" for c in ats.components)
    priority = ", ".join(
        f"{d.skill_id} (required by {len(d.required_by)}/{len(gap.target_jd_ids)})"
        for d in gap.priority_gaps(8)
    )
    user = (
        f"Target role family: {gap.role_family.value}.\n"
        f"Deterministic ATS score: {ats.total_score:.1f}/100. Components: {components}.\n"
        f"Missing ATS keywords: {', '.join(ats.missing_keywords[:12]) or 'none'}.\n"
        f"Required-skill coverage across {len(gap.target_jd_ids)} postings: "
        f"{gap.required_coverage:.0f}%. Common-requirement coverage: "
        f"{gap.common_required_coverage:.0f}%.\n"
        f"Matched skills: {', '.join(gap.matched) or 'none'}.\n"
        f"Gap skill IDs by priority: {priority or 'none'}.\n"
        + untrusted("resume", _resume_digest(resume), limit=5000)
    )
    draft = await llm.generate(ResumeFeedbackDraft, _SYSTEM_FEEDBACK, user)

    dropped: list[str] = []
    strengths = []
    for strength in draft.strengths:
        claimed = set(taxonomy.skill_ids(strength))
        unsupported = claimed - owned
        if unsupported:
            dropped.append(f"strength claims {sorted(unsupported)}: {strength}")
        else:
            strengths.append(strength)
    recommendations = []
    for recommendation in draft.recommendations:
        invalid = [s for s in recommendation.skill_ids if s not in gap_ids]
        if invalid:
            recommendation = recommendation.model_copy(
                update={"skill_ids": [s for s in recommendation.skill_ids if s in gap_ids]}
            )
            dropped.append(f"recommendation skill ids not in gap: {invalid}")
        recommendations.append(recommendation)

    return ResumeFeedback(
        **draft.model_dump(exclude={"strengths", "recommendations"}),
        strengths=strengths,
        recommendations=recommendations,
        resume_id=gap.resume_id,
        role_family=gap.role_family,
        ats_report_id=ats.report_id,
        skill_gap_id=gap.report_id,
        ats_score=ats.total_score,
        required_coverage=gap.required_coverage,
        missing_keywords=ats.missing_keywords,
        dropped_claims=dropped,
    )


def _resume_digest(resume: ResumeParse) -> str:
    parts = [f"Summary: {resume.summary or '(none)'}"]
    for entry in resume.experience:
        parts.append(f"Experience: {entry.title} at {entry.company}")
        parts.extend(f"  - {b.text}" for b in entry.bullets[:5])
    for project in resume.projects:
        parts.append(f"Project: {project.name} — {project.description or ''}")
        parts.extend(f"  - {b.text}" for b in project.bullets[:4])
    parts.append("Skills: " + ", ".join(m.name for m in resume.skills))
    return "\n".join(parts)


# --- bullet rewrites ---------------------------------------------------------------


def select_bullets(
    resume: ResumeParse, limit: int = 8
) -> list[tuple[BulletRef, str, ResumeBullet]]:
    """Weakest bullets first: no metric, no action verb, then shortest."""

    labelled: list[tuple[BulletSection, int, str, list[ResumeBullet]]] = [
        (BulletSection.EXPERIENCE, index, f"{entry.title} at {entry.company}", entry.bullets)
        for index, entry in enumerate(resume.experience)
    ] + [
        (BulletSection.PROJECTS, index, entry.name, entry.bullets)
        for index, entry in enumerate(resume.projects)
    ]
    candidates: list[tuple[tuple[int, int, int], BulletRef, str, ResumeBullet]] = []
    for section, entry_index, label, bullets in labelled:
        for bullet_index, bullet in enumerate(bullets):
            weakness = (int(bullet.has_metric), int(bullet.has_action_verb), bullet.word_count)
            ref = BulletRef(section=section, entry_index=entry_index, bullet_index=bullet_index)
            candidates.append((weakness, ref, label, bullet))
    candidates.sort(key=lambda item: item[0])
    return [(ref, label, bullet) for _, ref, label, bullet in candidates[:limit]]


def check_rewrite(
    original: str, rewritten: str, owned_skills: set[str], taxonomy: Taxonomy
) -> str | None:
    """Return a rejection reason, or None when the rewrite is acceptable."""

    if rewritten.strip().casefold() == original.strip().casefold():
        return "unchanged"
    if len(rewritten.split()) > MAX_REWRITE_WORDS:
        return f"longer than {MAX_REWRITE_WORDS} words"
    without_placeholders = _PLACEHOLDER.sub(" ", rewritten)
    new_numbers = set(_NUMBER.findall(without_placeholders)) - set(_NUMBER.findall(original))
    if new_numbers:
        return f"introduces numbers not in the original: {sorted(new_numbers)}"
    original_skills = set(taxonomy.skill_ids(original))
    new_skills = set(taxonomy.skill_ids(without_placeholders)) - original_skills - owned_skills
    if new_skills:
        return f"introduces skills not on the resume: {sorted(new_skills)}"
    return None


async def rewrite_bullets(
    llm: StructuredLLM,
    resume: ResumeParse,
    *,
    target_skill_ids: list[str] | None = None,
    limit: int = 6,
    taxonomy: Taxonomy | None = None,
) -> tuple[list[BulletRewrite], list[RejectedRewrite]]:
    taxonomy = taxonomy or get_taxonomy()
    selected = select_bullets(resume, limit=limit)
    if not selected:
        raise ResumeReviewError("The resume has no experience or project bullets to improve.")

    refs = {f"b{index}": item for index, item in enumerate(selected, start=1)}
    listing = "\n".join(
        f"{ref_id} [{label}]: {bullet.text}" for ref_id, (_, label, bullet) in refs.items()
    )
    targets = ", ".join(target_skill_ids or []) or "none"
    user = (
        f"Target role keywords to emphasize only where the bullet already supports them: "
        f"{targets}\n" + untrusted("resume", listing, limit=5000)
    )
    draft = await llm.generate(BulletRewriteSetDraft, _SYSTEM_REWRITE, user)

    owned = set(resume_skill_ids(resume))
    accepted: list[BulletRewrite] = []
    rejected: list[RejectedRewrite] = []
    used: set[str] = set()
    for item in draft.rewrites:
        if item.ref_id not in refs:
            rejected.append(RejectedRewrite(ref_id=item.ref_id, reason="unknown bullet reference"))
            continue
        if item.ref_id in used:
            rejected.append(RejectedRewrite(ref_id=item.ref_id, reason="duplicate rewrite"))
            continue
        ref, label, bullet = refs[item.ref_id]
        reason = check_rewrite(bullet.text, item.rewritten, owned, taxonomy)
        if reason is not None:
            rejected.append(RejectedRewrite(ref_id=item.ref_id, reason=reason))
            continue
        used.add(item.ref_id)
        accepted.append(
            BulletRewrite(
                ref=ref,
                entry_label=label,
                original=bullet.text,
                rewritten=item.rewritten.strip(),
                rationale=item.rationale,
                needs_metric=bool(_PLACEHOLDER.search(item.rewritten)),
            )
        )
    return accepted, rejected


def apply_rewrites(resume: ResumeParse, rewrites: list[BulletRewrite]) -> dict:
    """Build a ``ResumeCorrections`` payload replacing only the rewritten bullets.

    Fails if the parse changed since the proposal (the original text no longer matches).
    """

    experience = [entry.model_copy(deep=True) for entry in resume.experience]
    projects = [entry.model_copy(deep=True) for entry in resume.projects]
    touched: set[BulletSection] = set()
    for rewrite in rewrites:
        entries = experience if rewrite.ref.section is BulletSection.EXPERIENCE else projects
        try:
            entry = entries[rewrite.ref.entry_index]
            current = entry.bullets[rewrite.ref.bullet_index]
        except IndexError as exc:
            raise ResumeReviewError(
                "The resume changed since these rewrites were proposed."
            ) from exc
        if current.text != rewrite.original:
            raise ResumeReviewError("The resume changed since these rewrites were proposed.")
        entry.bullets[rewrite.ref.bullet_index] = make_bullet(rewrite.rewritten)
        touched.add(rewrite.ref.section)

    payload: dict = {"mark_reviewed": False}
    if BulletSection.EXPERIENCE in touched:
        payload["experience"] = [entry.model_dump(mode="json") for entry in experience]
    if BulletSection.PROJECTS in touched:
        payload["projects"] = [entry.model_dump(mode="json") for entry in projects]
    return payload

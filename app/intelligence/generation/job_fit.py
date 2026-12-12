"""LLM review of one resume against one specific posting (the "hybrid ATS").

The deterministic ATS and match reports stay the source of every score. The model
adds what rules cannot: requirements the resume meets in different words, requirements
it does not meet, and concrete advice. Every claim is checked before it is kept:

* a semantic match must quote evidence that actually appears in the resume text;
* a requirement (matched or missing) must come from the posting text;
* "keywords to add" must appear in the posting and are framed as "only if true";
* failed items are dropped and counted, never repaired.
"""

import re

from app.intelligence.generation.llm import StructuredLLM, untrusted
from app.schemas.ats import ATSReport
from app.schemas.jd import JobDescription
from app.schemas.jobs import (
    CompanyProfile,
    JobFitReview,
    JobFitReviewDraft,
    MissingRequirement,
    SemanticMatch,
)
from app.schemas.match import MatchReport

_WORD = re.compile(r"[a-z0-9+#.]+")
_STOP = {
    "a", "an", "and", "the", "of", "to", "in", "on", "for", "with", "or", "is", "are",
    "be", "as", "at", "by", "from", "this", "that", "you", "your", "we", "our", "will",
    "have", "has", "experience", "knowledge", "strong", "good", "ability", "skills",
}  # fmt: skip

_SYSTEM = (
    "You are an experienced technical recruiter comparing one resume with one job "
    "posting. Deterministic scores are provided; do not produce or change any score. "
    "Find (1) posting requirements the resume satisfies, possibly in different words, "
    "quoting the exact supporting resume text; (2) important posting requirements the "
    "resume does not show; (3) up to 6 concrete, honest improvements. Keywords to add "
    "must come from the posting and are only to be added if the candidate truly has "
    "that experience. Never invent experience, metrics, or skills for the candidate. "
    "When company context is given (skills the company asks for across its other open "
    "roles, computed from its career page), use it to prioritise advice, but every "
    "requirement you list must still come from this posting."
)


def _tokens(text: str) -> set[str]:
    return {token for token in _WORD.findall(text.casefold()) if token not in _STOP}


def _normalized(text: str) -> str:
    return " ".join(_WORD.findall(text.casefold()))


def supported_by(claim: str, source: str, *, min_share: float) -> bool:
    """Exact (normalized) substring, or most of the claim's content words in the source."""

    if not claim.strip():
        return False
    if _normalized(claim) and _normalized(claim) in _normalized(source):
        return True
    words = _tokens(claim)
    return bool(words) and len(words & _tokens(source)) / len(words) >= min_share


def check_review(draft: JobFitReviewDraft, resume_text: str, posting_text: str) -> JobFitReview:
    dropped = 0
    matches: list[SemanticMatch] = []
    for item in draft.semantic_matches:
        if supported_by(item.resume_evidence, resume_text, min_share=0.85) and supported_by(
            item.requirement, posting_text, min_share=0.6
        ):
            matches.append(item)
        else:
            dropped += 1

    missing: list[MissingRequirement] = []
    for gap in draft.missing_requirements:
        if supported_by(gap.requirement, posting_text, min_share=0.6):
            missing.append(gap)
        else:
            dropped += 1

    keywords: list[str] = []
    for keyword in draft.keywords_to_add_if_true:
        if supported_by(keyword, posting_text, min_share=1.0) and keyword not in keywords:
            keywords.append(keyword)
        else:
            dropped += 1

    return JobFitReview(
        fit_summary=draft.fit_summary.strip(),
        semantic_matches=matches,
        missing_requirements=missing,
        advice=[line.strip() for line in draft.advice if line.strip()][:6],
        keywords_to_add_if_true=keywords,
        dropped_items=dropped,
    )


def _company_context(company: CompanyProfile) -> str:
    skills = ", ".join(
        f"{s.name} ({s.share:.0%} of roles; candidate {'has' if s.you_have else 'lacks'} it)"
        for s in company.skills
    )
    return (
        f"Company context (computed from {company.analyzed_roles} other open "
        f"{company.company} roles in this field): {skills or 'no recurring skills'}"
    )


async def review_job_fit(
    llm: StructuredLLM,
    *,
    resume_text: str,
    job: JobDescription,
    ats: ATSReport,
    match: MatchReport,
    company: CompanyProfile | None = None,
) -> JobFitReview:
    scores = (
        f"Deterministic ATS-style score: {ats.total_score:.1f}/100\n"
        f"Deterministic match score: {match.total_score:.1f}/100\n"
        f"Skills matched by rules: {', '.join(match.matched_skills) or 'none'}\n"
        f"Required skills missing by rules: {', '.join(match.missing_required_skills) or 'none'}"
    )
    user = "\n\n".join(
        [
            f"Role: {job.role} at {job.company} ({job.location})",
            scores,
            *([_company_context(company)] if company else []),
            untrusted("job_posting", job.raw_text, limit=8000),
            untrusted("resume", resume_text, limit=8000),
        ]
    )
    draft = await llm.generate(JobFitReviewDraft, _SYSTEM, user)
    return check_review(draft, resume_text, job.raw_text)

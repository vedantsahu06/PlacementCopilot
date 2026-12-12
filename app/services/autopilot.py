"""Career agents run: every specialist, in one LangGraph run, streamed step by step.

The flow is fixed, so it is a deterministic graph rather than an LLM supervisor:
routing costs no Gemini calls and the free-tier quota goes to the content.

    resume_agent → job_market_agent ─┬→ ats_agent (rank all) ──→ review (AI, top N)
                                     └→ learning_agent (gap) ─┬→ roadmap         (AI)
                                                              └→ interview_agent (AI)

The three Gemini steps land in the same superstep, so they run concurrently.

Each node catches its own failures and reports them as an ``error`` step, so one
failed step (say, Gemini quota) never hides the results of the others.
"""

import asyncio
import logging
import operator
from collections import Counter
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.intelligence.generation.llm import StructuredLLM
from app.intelligence.jd.live import family_from_skills, family_from_title
from app.intelligence.scoring import score_match
from app.intelligence.scoring.common import estimate_experience_years
from app.schemas.api import JobSummary
from app.schemas.autopilot import (
    AgentName,
    AgentRunRequest,
    AgentRunResult,
    AgentStep,
    CareerProfile,
    StepStatus,
)
from app.schemas.career import InterviewSession, Roadmap
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jobs import JobFitReport, JobSearchRequest, JobSearchResult
from app.schemas.resume import ResumeParse
from app.schemas.skill_gap import SkillGapReport
from app.schemas.taxonomy import SkillCategory
from app.services import career, workspace
from app.services.live_jobs import family_profiles
from app.services.storage import WorkspaceStore
from app.services.workspace import WorkspaceError

logger = logging.getLogger(__name__)

# What a job board understands for each family; seniority is left out of the query
# because it shrinks results a lot and is inferred from each posting's title instead.
SEARCH_TERMS: dict[RoleFamily, str] = {
    RoleFamily.BACKEND: "backend developer",
    RoleFamily.FRONTEND: "frontend developer",
    RoleFamily.FULLSTACK: "full stack developer",
    RoleFamily.MOBILE: "mobile app developer",
    RoleFamily.DATA_ENGINEERING: "data engineer",
    RoleFamily.DATA_SCIENCE: "data scientist",
    RoleFamily.AI_ML: "machine learning engineer",
    RoleFamily.DEVOPS_CLOUD: "devops engineer",
    RoleFamily.CYBERSECURITY: "cyber security analyst",
    RoleFamily.QA_AUTOMATION: "qa automation engineer",
    RoleFamily.EMBEDDED_IOT: "embedded engineer",
    RoleFamily.IT_NETWORK: "network engineer",
}

# Families where the main programming language changes which postings fit, so the
# search says "python backend developer" rather than "backend developer".
LANGUAGE_SPECIFIC = {
    RoleFamily.BACKEND, RoleFamily.FULLSTACK, RoleFamily.MOBILE,
    RoleFamily.QA_AUTOMATION, RoleFamily.EMBEDDED_IOT,
}  # fmt: skip
NOT_A_MAIN_LANGUAGE = {"sql", "bash", "shell", "html", "css", "yaml", "json", "markdown"}
SENIORITY_RANK = {Seniority.JUNIOR: 0, Seniority.MID: 1, Seniority.SENIOR: 2}
MIN_POSTINGS = 3

FAILED = "This step failed unexpectedly. The other results are still shown."


def main_language(parse: ResumeParse) -> str | None:
    """The language used most in experience and projects (evidence of real use)."""

    names = {
        m.skill_id: m.name
        for m in parse.skills
        if m.category is SkillCategory.LANGUAGE and m.skill_id not in NOT_A_MAIN_LANGUAGE
    }
    evidence = [e.skills for e in parse.experience] + [p.skills for p in parse.projects]
    used = Counter(skill_id for skills in evidence for skill_id in skills if skill_id in names)
    if used:
        return names[used.most_common(1)[0][0]]
    return next(iter(names.values()), None)


def within_reach(jobs: list[JobSummary], seniority: Seniority) -> list[JobSummary]:
    """Drop postings more than one level above the candidate, if enough remain."""

    limit = SENIORITY_RANK[seniority] + 1
    kept = [job for job in jobs if SENIORITY_RANK[job.seniority] <= limit]
    return kept if len(kept) >= MIN_POSTINGS else jobs


class RunState(TypedDict, total=False):
    profile: CareerProfile
    search: JobSearchResult
    top_ids: list[str]
    fits: list[JobFitReport]
    skill_gap: SkillGapReport
    roadmap: Roadmap
    interview: InterviewSession
    errors: Annotated[dict[str, str], operator.or_]


def infer_profile(parse: ResumeParse, request: AgentRunRequest) -> CareerProfile:
    """Target role, seniority and location from the parsed resume (no LLM)."""

    reasons: list[str] = []
    family = request.role_family
    if family is not None:
        reasons.append("Role chosen by you.")
    else:
        for entry in parse.experience:  # parser keeps resume order: most recent first
            family = family_from_title(entry.title)
            if family is not None:
                reasons.append(f'From your job title "{entry.title}".')
                break
    skills = [mention.skill_id for mention in parse.skills]
    if family is None:
        family = family_from_skills(skills, family_profiles())
        if family is not None:
            reasons.append("From the skills on your resume.")
    if family is None:
        family = RoleFamily.BACKEND
        reasons.append("No clear signal in the resume; defaulted to backend.")

    years = round(estimate_experience_years(parse.experience), 1)
    seniority = request.seniority
    if seniority is None:
        seniority = (
            Seniority.JUNIOR if years < 2 else Seniority.MID if years < 5 else Seniority.SENIOR
        )
        reasons.append(f"{years:g} years of experience on the resume → {seniority.value}.")

    query = request.query
    if not query:
        query = SEARCH_TERMS[family]
        language = main_language(parse) if family in LANGUAGE_SPECIFIC else None
        if language and language.casefold() not in query:
            query = f"{language.casefold()} {query}"
            reasons.append(f"Searching for {language} roles, your most-used language.")

    location = request.location
    if location is None and parse.contact.location:
        location = parse.contact.location.split(",")[0].strip() or None
        if location:
            reasons.append(f"Location {location} from your contact details.")

    return CareerProfile(
        role_family=family,
        seniority=seniority,
        experience_years=years,
        location=location,
        query=query.strip(),
        reasons=reasons,
    )


def _names(ids: list[str], gap: SkillGapReport) -> list[str]:
    names = {skill.skill_id: skill.name for skill in gap.skills}
    return [names.get(skill_id, skill_id) for skill_id in ids]


def build_graph(
    store: WorkspaceStore,
    llm: StructuredLLM | None,
    request: AgentRunRequest,
    owner_id: str | None,
) -> Any:
    resume_id = request.resume_id

    def emit(step: str, agent: AgentName, status: StepStatus, message: str, **data: Any) -> None:
        get_stream_writer()(
            AgentStep(step=step, agent=agent, status=status, message=message, data=data or None)
        )

    def failed(step: str, agent: AgentName, exc: Exception) -> dict[str, Any]:
        if isinstance(exc, WorkspaceError):
            message = str(exc)
        else:
            logger.exception("autopilot.%s failed", step)
            message = FAILED
        emit(step, agent, "error", message)
        return {"errors": {step: message}}

    async def resume_agent(state: RunState) -> dict[str, Any]:
        emit("profile", "resume_agent", "running", "Reading your resume to pick a target role…")
        try:
            bundle = await career.resume_for_owner(store, resume_id, owner_id)
            profile = infer_profile(bundle.parse, request)
        except Exception as exc:
            return failed("profile", "resume_agent", exc)
        label = profile.role_family.value.replace("_", " ")
        where = f" in {profile.location}" if profile.location else ""
        emit(
            "profile", "resume_agent", "done",
            f"Targeting {profile.seniority.value} {label} roles{where}.",
            reasons=profile.reasons,
        )  # fmt: skip
        return {"profile": profile}

    async def job_market_agent(state: RunState) -> dict[str, Any]:
        profile = state.get("profile")
        if profile is None:
            emit("search", "job_market_agent", "skipped", "Needs a target role.")
            return {}
        where = f" in {profile.location}" if profile.location else ""
        emit(
            "search",
            "job_market_agent",
            "running",
            f'Searching job boards for "{profile.query}"{where}…',
        )
        try:
            search = JobSearchRequest(
                text=profile.query,
                location=profile.location,
                role_family=profile.role_family,
                remote_only=request.remote_only,
                limit=10,
            )
            result = await career.search_jobs(search)
            if not result.jobs and profile.location:
                # A small city can have no postings; widen to the whole country.
                result = await career.search_jobs(search.model_copy(update={"location": None}))
        except Exception as exc:
            return failed("search", "job_market_agent", exc)
        found = len(result.jobs)
        kept = within_reach(result.jobs, profile.seniority)
        # Recount per source after filtering so the UI badge matches the list shown.
        counts = Counter(
            "company_pages" if job.source == "company" else "job_boards"
            for job in kept
            if job.source in ("company", "live")
        )
        result = result.model_copy(update={"jobs": kept, "sources": dict(counts)})
        above = found - len(result.jobs)
        aside = f" Set aside {above} above your level." if above else ""
        if result.source == "live":
            message = f"Found {found} current postings.{aside}"
        else:
            message = f"{result.fallback_reason} ({len(result.jobs)} postings)"
        emit("search", "job_market_agent", "done", message, source=result.source)
        return {"search": result}

    async def ats_agent(state: RunState) -> dict[str, Any]:
        search = state.get("search")
        if not search or not search.jobs:
            emit("ats", "ats_agent", "skipped", "No postings to score.")
            return {}
        emit(
            "ats",
            "ats_agent",
            "running",
            f"Scoring all {len(search.jobs)} postings against your resume…",
        )
        try:
            bundle = await career.resume_for_owner(store, resume_id, owner_id)
            ranked: list[tuple[float, str]] = []
            for summary in search.jobs:
                job = await workspace.get_job_or_404(summary.id)
                ranked.append(
                    (score_match(bundle.parse, job, resume_id=resume_id).total_score, job.id)
                )
            ranked.sort(key=lambda item: -item[0])
            top = [jd_id for _, jd_id in ranked[: request.fit_count]]
        except Exception as exc:
            return failed("ats", "ats_agent", exc)
        emit(
            "ats",
            "ats_agent",
            "done",
            f"Ranked {len(ranked)} postings; best match scores {ranked[0][0]:.0f}/100.",
        )
        return {"top_ids": top}

    async def review_agent(state: RunState) -> dict[str, Any]:
        top = state.get("top_ids") or []
        if not top:
            emit("review", "ats_agent", "skipped", "No ranked postings to review.")
            return {}
        reviewing = llm is not None
        emit(
            "review", "ats_agent", "running" if reviewing else "skipped",
            f"Gemini is reviewing your top {len(top)} postings…" if reviewing
            else "AI review is not configured (GEMINI_API_KEY); showing rule-based scores.",
        )  # fmt: skip
        results = await asyncio.gather(
            *(
                career.job_fit(
                    store,
                    llm,
                    owner_id=owner_id,
                    resume_id=resume_id,
                    jd_id=jd_id,
                    include_review=reviewing,
                )  # fmt: skip
                for jd_id in top
            ),
            return_exceptions=True,
        )
        fits = [r for r in results if isinstance(r, JobFitReport)]
        problems = [r for r in results if isinstance(r, BaseException)]
        for problem in problems:
            logger.warning("autopilot.job_fit failed error=%s", type(problem).__name__)
        if not fits:
            return failed(
                "review",
                "ats_agent",
                problems[0] if isinstance(problems[0], Exception) else RuntimeError(),
            )
        if reviewing:
            reviewed = [f for f in fits if f.review is not None]
            if reviewed:
                dropped = sum(f.review.dropped_items for f in reviewed if f.review)
                note = f" {dropped} unsupported AI claims were removed." if dropped else ""
                emit("review", "ats_agent", "done", f"{len(reviewed)} AI reviews ready.{note}")
            else:
                reason = fits[0].review_unavailable_reason or "AI review failed."
                emit("review", "ats_agent", "error", f"{reason} Rule-based scores are still shown.")
        return {"fits": fits}

    async def learning_agent(state: RunState) -> dict[str, Any]:
        profile = state.get("profile")
        if profile is None:
            emit("gap", "learning_agent", "skipped", "Needs a target role.")
            return {}
        emit(
            "gap",
            "learning_agent",
            "running",
            "Comparing your skills with what these postings require…",
        )
        search = state.get("search")
        jd_ids = [
            j.id for j in (search.jobs if search else []) if j.role_family == profile.role_family
        ]
        try:
            gap = await career.run_skill_gap(
                store, resume_id, owner_id=owner_id, role_family=profile.role_family,
                seniority=profile.seniority, jd_ids=jd_ids or None,
            )  # fmt: skip
        except Exception as exc:
            return failed("gap", "learning_agent", exc)
        top = _names([s.skill_id for s in gap.priority_gaps(4)], gap)
        emit(
            "gap", "learning_agent", "done",
            f"You cover {gap.required_coverage:.0f}% of required skills"
            + (f"; biggest gaps: {', '.join(top)}." if top else "."),
        )  # fmt: skip
        return {"skill_gap": gap}

    async def roadmap_agent(state: RunState) -> dict[str, Any]:
        gap = state.get("skill_gap")
        if gap is None or llm is None:
            reason = "Needs the skill gap." if gap is None else "Needs Gemini (GEMINI_API_KEY)."
            emit("roadmap", "learning_agent", "skipped", reason)
            return {}
        emit(
            "roadmap", "learning_agent", "running",
            f"Planning {request.weeks} weeks at {request.hours_per_week:g} h/week…",
        )  # fmt: skip
        try:
            roadmap = await career.create_roadmap(
                store, llm, owner_id=owner_id, resume_id=resume_id, skill_gap_id=gap.report_id,
                role_family=gap.role_family, weeks=request.weeks,
                hours_per_week=request.hours_per_week, seniority=gap.seniority,
            )  # fmt: skip
        except Exception as exc:
            return failed("roadmap", "learning_agent", exc)
        emit("roadmap", "learning_agent", "done", f"Roadmap ready: {len(roadmap.items)} topics.")
        return {"roadmap": roadmap}

    async def interview_agent(state: RunState) -> dict[str, Any]:
        gap = state.get("skill_gap")
        if gap is None or llm is None:
            reason = "Needs the skill gap." if gap is None else "Needs Gemini (GEMINI_API_KEY)."
            emit("interview", "interview_agent", "skipped", reason)
            return {}
        emit(
            "interview",
            "interview_agent",
            "running",
            "Writing interview questions from your projects and gaps…",
        )
        try:
            session = await career.start_interview(
                store, llm, owner_id=owner_id, resume_id=resume_id, role_family=gap.role_family,
                seniority=gap.seniority, count=request.interview_questions,
                focus_skill_ids=gap.matched[:6] + [d.skill_id for d in gap.priority_gaps(4)],
            )  # fmt: skip
        except Exception as exc:
            return failed("interview", "interview_agent", exc)
        emit(
            "interview",
            "interview_agent",
            "done",
            f"{len(session.questions)} questions ready to practise.",
        )
        return {"interview": session}

    graph = StateGraph(RunState)
    nodes: dict[str, Callable[..., Any]] = {
        "resume_agent": resume_agent,
        "job_market_agent": job_market_agent,
        "ats_agent": ats_agent,
        "review": review_agent,
        "learning_agent": learning_agent,
        "roadmap": roadmap_agent,
        "interview_agent": interview_agent,
    }
    for name, node in nodes.items():
        graph.add_node(name, node)
    graph.add_edge(START, "resume_agent")
    graph.add_edge("resume_agent", "job_market_agent")
    graph.add_edge("job_market_agent", "ats_agent")
    graph.add_edge("job_market_agent", "learning_agent")
    graph.add_edge("learning_agent", "roadmap")
    graph.add_edge("learning_agent", "interview_agent")
    graph.add_edge("ats_agent", "review")
    for name in ("review", "roadmap", "interview_agent"):
        graph.add_edge(name, END)
    return graph.compile(name="career_agents")


async def run_career_agents(
    store: WorkspaceStore,
    llm: StructuredLLM | None,
    request: AgentRunRequest,
    owner_id: str | None,
) -> AsyncIterator[AgentStep | AgentRunResult]:
    """Yield progress steps as they happen, then one final result."""

    graph = build_graph(store, llm, request, owner_id)
    state: dict[str, Any] = {}
    async for mode, chunk in graph.astream({"errors": {}}, stream_mode=["custom", "values"]):
        if mode == "custom" and isinstance(chunk, AgentStep):
            yield chunk
        elif mode == "values":
            state = chunk
    yield AgentRunResult(
        resume_id=request.resume_id,
        profile=state.get("profile"),
        search=state.get("search"),
        fits=sorted(state.get("fits") or [], key=lambda f: -f.match.total_score),
        skill_gap=state.get("skill_gap"),
        roadmap=state.get("roadmap"),
        interview=state.get("interview"),
        errors=state.get("errors") or {},
    )

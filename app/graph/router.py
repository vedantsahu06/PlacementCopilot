"""Hybrid supervisor routing.

The router classifies a request into one of six intents and fills fixed slots.
It never chooses an arbitrary tool and never computes a score. ``auto`` prefers
Gemini when a key is configured, then falls back to deterministic rules whenever
the model is unavailable, slow, or unsure.
"""

import logging
import re
from dataclasses import dataclass
from typing import Protocol

from langchain_core.language_models import BaseChatModel
from pydantic import Field

from app.config import Settings, get_settings
from app.schemas.agent import AgentIntent, AgentPlan
from app.schemas.common import ROLE_FAMILIES, RoleFamily, SchemaModel, Seniority
from app.services import catalog
from app.services.gemini import get_chat_model

logger = logging.getLogger(__name__)

_RESUME_INTENTS = {
    AgentIntent.REVIEW_RESUME,
    AgentIntent.ATS_SCORE,
    AgentIntent.MATCH_JOB,
    AgentIntent.CORRECT_RESUME,
}

_ROLE_ALIASES: dict[RoleFamily, tuple[str, ...]] = {
    RoleFamily.BACKEND: ("backend", "back end", "back-end", "server side", "api engineer"),
    RoleFamily.FRONTEND: ("frontend", "front end", "front-end", "react engineer", "ui engineer"),
    RoleFamily.FULLSTACK: ("fullstack", "full stack", "full-stack"),
    RoleFamily.MOBILE: ("mobile", "ios", "android", "react native"),
    RoleFamily.DATA_ENGINEERING: ("data engineering", "data engineer", "etl", "data pipeline"),
    RoleFamily.DATA_SCIENCE: ("data science", "data scientist", "analytics"),
    RoleFamily.AI_ML: (
        "machine learning",
        "deep learning",
        "artificial intelligence",
        "ai/ml",
        "ml engineer",
        "ai engineer",
        "ai",
        "ml",
    ),
    RoleFamily.DEVOPS_CLOUD: ("devops", "dev ops", "cloud", "sre", "platform engineering"),
    RoleFamily.CYBERSECURITY: ("cybersecurity", "cyber security", "security engineer", "infosec"),
    RoleFamily.QA_AUTOMATION: ("qa", "quality assurance", "automation testing", "test engineer"),
    RoleFamily.EMBEDDED_IOT: ("embedded", "iot", "firmware"),
    RoleFamily.IT_NETWORK: ("it network", "networking", "network engineer", "sysadmin"),
}

_SENIORITY_ALIASES: dict[Seniority, tuple[str, ...]] = {
    Seniority.JUNIOR: ("junior", "entry level", "entry-level", "fresher", "graduate", "intern"),
    Seniority.MID: ("mid level", "mid-level", "midlevel", "intermediate", "mid"),
    Seniority.SENIOR: ("senior", "lead", "staff", "principal"),
}

_CORRECTION_PATTERNS = (
    "fix my resume",
    "correct my resume",
    "update my resume",
    "edit my resume",
    "change my resume",
    "add skill",
    "remove skill",
    "add to my skills",
    "remove from my skills",
    "rewrite my summary",
    "improve my summary",
    "update my summary",
    "change my summary",
    "fix my summary",
    "edit my summary",
    "change my email",
    "update my email",
    "change my phone",
    "update my phone",
    "change my name",
    "update my name",
    "change my location",
    "update my location",
)

_MATCH_PATTERNS = (
    "match",
    "good fit",
    "job fit",
    "fit for",
    "compare me",
    "compare my resume",
)

_ATS_PATTERNS = (
    "ats",
    "applicant tracking",
    "resume score",
    "score my resume",
    "score this resume",
    "keyword gap",
    "keywords",
)

_REVIEW_PATTERNS = (
    "review my resume",
    "review this resume",
    "review the resume",
    "review it",
    "check my resume",
    "check this resume",
    "look at my resume",
    "resume quality",
    "parse my resume",
    "what is wrong with my resume",
    "what's wrong with my resume",
)

_INSIGHTS_PATTERNS = (
    "role insight",
    "role insights",
    "market",
    "trend",
    "salary",
    "demand",
    "hiring",
    "openings",
    "job listings",
    "roles",
    "role families",
    "what skills",
    "which skills",
    "skills for",
    "skills should i learn",
    "skills to learn",
)


@dataclass(frozen=True)
class RoutingInput:
    message: str
    resume_id: str | None = None
    jd_id: str | None = None
    role_family: RoleFamily | None = None
    seniority: Seniority | None = None


class SupervisorRouter(Protocol):
    """Routing contract shared by the rule, Gemini, and auto routers."""

    async def route(self, routing: RoutingInput) -> AgentPlan: ...


class RuleRouter:
    """Deterministic, testable routing for the common request shapes."""

    async def route(self, routing: RoutingInput) -> AgentPlan:
        message = routing.message.casefold()
        resume_id, jd_id = _context_ids(routing)
        role_family = routing.role_family or _detect_role(message) or _role_for_job(jd_id)
        seniority = routing.seniority or _detect_seniority(message)

        intent = _classify(message, role_family, jd_id)
        plan = AgentPlan(
            intent=intent,
            resume_id=resume_id,
            jd_id=jd_id,
            role_family=role_family,
            seniority=seniority,
            confidence=1.0 if intent is not AgentIntent.CLARIFY else 0.0,
            rationale="deterministic rules",
        )
        return _finalize_plan(plan, routing)


class GeminiRouter:
    """Structured-output classifier. IDs always come from the request, never the model."""

    def __init__(self, model: BaseChatModel | None = None) -> None:
        self._model = model

    async def route(self, routing: RoutingInput) -> AgentPlan:
        settings = get_settings()
        model = self._model or get_chat_model(
            model=settings.gemini_lite_model,
            temperature=0.0,
            max_output_tokens=512,
        )
        structured = model.with_structured_output(_RouterDecision)
        prompt = _router_prompt(routing)
        try:
            decision = await structured.ainvoke(prompt)
        except Exception as exc:
            raise RouterError(f"Gemini routing failed: {exc}") from exc

        if not isinstance(decision, _RouterDecision):
            decision = _RouterDecision.model_validate(decision)

        resume_id, jd_id = _context_ids(routing)
        role_family = (
            routing.role_family
            or decision.role_family
            or _detect_role(routing.message.casefold())
            or _role_for_job(jd_id)
        )
        seniority = (
            routing.seniority or decision.seniority or _detect_seniority(routing.message.casefold())
        )
        plan = AgentPlan(
            intent=decision.intent,
            resume_id=resume_id,
            jd_id=jd_id,
            role_family=role_family,
            seniority=seniority,
            confidence=decision.confidence,
            rationale=decision.rationale,
        )
        if decision.clarification and plan.intent is AgentIntent.CLARIFY:
            plan = plan.model_copy(update={"clarification": decision.clarification})
        return _finalize_plan(plan, routing)


class RouterError(Exception):
    """Gemini routing could not produce a usable decision."""


class AutoRouter:
    """Use a confident Gemini decision; otherwise use deterministic rules."""

    def __init__(self, rules: RuleRouter, gemini: GeminiRouter | None) -> None:
        self.rules = rules
        self.gemini = gemini

    async def route(self, routing: RoutingInput) -> AgentPlan:
        rule_plan = await self.rules.route(routing)
        if self.gemini is None:
            return rule_plan
        try:
            gemini_plan = await self.gemini.route(routing)
        except RouterError as exc:
            logger.warning("Falling back to rule routing: %s", exc)
            return rule_plan

        if gemini_plan.intent is not AgentIntent.CLARIFY and gemini_plan.confidence >= 0.5:
            return gemini_plan
        if rule_plan.intent is not AgentIntent.CLARIFY:
            return rule_plan
        return gemini_plan


def build_router(settings: Settings) -> RuleRouter | GeminiRouter | AutoRouter:
    if settings.agent_router == "rules":
        return RuleRouter()
    if settings.agent_router == "gemini":
        if not settings.has_gemini:
            raise RuntimeError("AGENT_ROUTER=gemini requires GEMINI_API_KEY")
        return GeminiRouter()
    if not settings.has_gemini:
        return RuleRouter()
    return AutoRouter(RuleRouter(), GeminiRouter())


class _RouterDecision(SchemaModel):
    intent: AgentIntent
    role_family: RoleFamily | None = None
    seniority: Seniority | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    clarification: str | None = None
    rationale: str | None = None


def _context_ids(routing: RoutingInput) -> tuple[str | None, str | None]:
    message = routing.message
    resume_id = routing.resume_id or _extract_id(message, "res_")
    jd_id = routing.jd_id or _extract_id(message, "jd_")
    return resume_id, jd_id


def _extract_id(text: str, prefix: str) -> str | None:
    match = re.search(rf"\b{re.escape(prefix)}[a-z0-9]{{8,}}\b", text, re.IGNORECASE)
    return match.group(0) if match else None


def _role_for_job(jd_id: str | None) -> RoleFamily | None:
    if jd_id is None:
        return None
    job = catalog.get_job(jd_id)
    return job.role_family if job is not None else None


def _detect_role(message: str) -> RoleFamily | None:
    candidates: list[tuple[int, RoleFamily]] = []
    for family, aliases in _ROLE_ALIASES.items():
        for alias in aliases:
            if _has_alias(message, alias):
                candidates.append((len(alias), family))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def _detect_seniority(message: str) -> Seniority | None:
    candidates: list[tuple[int, Seniority]] = []
    for seniority, aliases in _SENIORITY_ALIASES.items():
        for alias in aliases:
            if _has_alias(message, alias):
                candidates.append((len(alias), seniority))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def _has_alias(message: str, alias: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", message) is not None


def _has_any(message: str, patterns: tuple[str, ...]) -> bool:
    """Match at a word start, so "ats" skips "stats" but "match" still finds "matching"."""

    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(pattern)}", message) is not None
        for pattern in patterns
    )


def _classify(message: str, role_family: RoleFamily | None, jd_id: str | None) -> AgentIntent:
    if _has_any(message, _CORRECTION_PATTERNS):
        return AgentIntent.CORRECT_RESUME
    if _has_any(message, _MATCH_PATTERNS):
        return AgentIntent.MATCH_JOB
    # Explicit ATS wording wins over the "a job is selected" heuristic below.
    if _has_any(message, _ATS_PATTERNS):
        return AgentIntent.ATS_SCORE
    if jd_id and _has_any(message, ("job", "role", "this posting")):
        return AgentIntent.MATCH_JOB
    if _has_any(message, _REVIEW_PATTERNS):
        return AgentIntent.REVIEW_RESUME
    if _has_any(message, _INSIGHTS_PATTERNS):
        return AgentIntent.ROLE_INSIGHTS
    if role_family is not None and len(message.split()) <= 5:
        return AgentIntent.ROLE_INSIGHTS
    return AgentIntent.CLARIFY


def _finalize_plan(plan: AgentPlan, routing: RoutingInput) -> AgentPlan:
    """Validate required slots and turn missing context into a clarification."""

    intent = plan.intent
    if intent in _RESUME_INTENTS and plan.resume_id is None:
        return _clarify(
            plan,
            "Upload or select a resume first, then ask me again.",
        )

    if intent is AgentIntent.ATS_SCORE and plan.role_family is None:
        return _clarify(
            plan,
            "Which role family should I score against? " + _role_choices(),
        )

    if intent is AgentIntent.MATCH_JOB and plan.jd_id is None:
        return _clarify(
            plan,
            "Which job should I match? Pick a job from Role Insights first.",
        )

    if intent is AgentIntent.CLARIFY:
        clarification = plan.clarification or _default_clarification(routing.message)
        return plan.model_copy(update={"clarification": clarification})

    return plan.model_copy(update={"clarification": None})


def _clarify(plan: AgentPlan, message: str) -> AgentPlan:
    return plan.model_copy(
        update={"intent": AgentIntent.CLARIFY, "clarification": message, "confidence": 0.0}
    )


def _role_choices() -> str:
    return ", ".join(family.value for family in ROLE_FAMILIES)


def _default_clarification(message: str) -> str:
    if not message.strip():
        return "What would you like me to do with this resume?"
    return (
        "I can review this resume, run an ATS score, match it to a job, "
        "explore role insights, or draft small corrections. Which one do you need?"
    )


def _router_prompt(routing: RoutingInput) -> list[tuple[str, str]]:
    context = [
        f"resume_id: {routing.resume_id or '(none)'}",
        f"jd_id: {routing.jd_id or '(none)'}",
        f"role_family: {routing.role_family.value if routing.role_family else '(none)'}",
        f"seniority: {routing.seniority.value if routing.seniority else '(none)'}",
    ]
    system = (
        "Classify one placement-copilot request into exactly one intent: "
        "review_resume, ats_score, match_job, role_insights, correct_resume, or clarify. "
        "review_resume inspects the stored parse. ats_score needs a role_family. "
        "match_job needs a jd_id. role_insights explores market data. "
        "correct_resume is only for contact fields, summary, or skill add/remove. "
        "Use clarify when the request is ambiguous or required context is missing. "
        "Never invent resume or job IDs. Never compute a score. "
        "Available role families: "
        + ", ".join(family.value for family in ROLE_FAMILIES)
        + ". Available seniorities: junior, mid, senior. "
        "Return a short rationale and a confidence from 0 to 1."
    )
    user = "\n".join([f"Request: {routing.message}", "Context:", *context])
    return [("system", system), ("human", user)]

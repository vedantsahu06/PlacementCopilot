"""Bounded correction drafting.

Gemini may only propose contact, summary, and skill changes. The tool layer
re-validates the proposal against the stored parse and the taxonomy before a
human ever sees it. No other resume field can be changed through the agent.
"""

from typing import Protocol, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable

from app.intelligence.taxonomy import get_taxonomy
from app.schemas.agent import AgentCorrectionDraft
from app.schemas.resume import ResumeParse
from app.services.gemini import get_chat_model


class CorrectionDraftError(Exception):
    """The drafter could not produce a usable, bounded proposal."""


class CorrectionDrafter(Protocol):
    async def draft(self, parse: ResumeParse, instruction: str) -> AgentCorrectionDraft: ...


_SYSTEM_PROMPT = """You are a conservative resume correction assistant.

Return a correction proposal for exactly these fields:
- contact: name, email, phone, or location
- summary
- skill additions or removals, using ONLY IDs from the allowed skill list

Rules:
1. Never invent facts. Change only what the user explicitly asks to change.
2. Never edit education, experience, projects, certifications, or achievements.
3. Never claim that a change is saved. You are only drafting a proposal.
4. If the request is ambiguous, leave fields empty and explain what is missing.
5. If the request is outside the allowed fields, leave fields empty and explain
   that the Review screen handles detailed entry edits.
6. Use only skill IDs that appear in the allowed list. Never emit a display name
   as a skill ID.
"""


class GeminiCorrectionDrafter:
    """Draft corrections with one structured-output Gemini call."""

    def __init__(self, model: BaseChatModel | None = None) -> None:
        self._model = model
        self._structured: Runnable[object, AgentCorrectionDraft] | None = None

    def _chain(self) -> Runnable[object, AgentCorrectionDraft]:
        if self._structured is None:
            model = self._model or get_chat_model(temperature=0.0, max_output_tokens=1024)
            self._structured = cast(
                Runnable[object, AgentCorrectionDraft],
                model.with_structured_output(AgentCorrectionDraft),
            )
        return self._structured

    async def draft(self, parse: ResumeParse, instruction: str) -> AgentCorrectionDraft:
        request = _draft_request(parse, instruction)
        try:
            result = await self._chain().ainvoke(request)
        except Exception as exc:
            raise CorrectionDraftError(f"Gemini could not draft corrections: {exc}") from exc

        if isinstance(result, AgentCorrectionDraft):
            return result
        try:
            return AgentCorrectionDraft.model_validate(result)
        except Exception as exc:
            raise CorrectionDraftError("Gemini returned an invalid correction draft.") from exc


def _draft_request(parse: ResumeParse, instruction: str) -> list[tuple[str, str]]:
    taxonomy = get_taxonomy()
    current_skills = [skill.skill_id for skill in parse.skills]
    contact = parse.contact
    skill_catalog = "\n".join(
        f"{skill.id} | {skill.name} | {skill.category.value}" for skill in taxonomy.skills
    )
    current = "\n".join(
        [
            f"Name: {contact.name or '(missing)'}",
            f"Email: {contact.email or '(missing)'}",
            f"Phone: {contact.phone or '(missing)'}",
            f"Location: {contact.location or '(missing)'}",
            f"Summary: {parse.summary or '(missing)'}",
            f"Current skill IDs: {', '.join(current_skills) or '(none)'}",
        ]
    )
    user_prompt = (
        f"User request:\n{instruction.strip()}\n\n"
        f"Current resume fields:\n{current}\n\n"
        f"Allowed skill IDs:\n{skill_catalog}\n"
    )
    return [("system", _SYSTEM_PROMPT), ("human", user_prompt)]

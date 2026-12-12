"""Interview question generation and answer evaluation.

Validation applied to the model's questions:
  * near-duplicate questions are removed (normalized text);
  * skill IDs not in the taxonomy are dropped;
  * a ``project`` question must name a project that exists on the resume;
  * the set is trimmed to the requested count.

Answer scores are deterministic: a weighted mean of the four 0-5 rubric scores,
scaled to 0-100. Blank or trivially short answers are scored without an LLM call.
"""

import re
from uuid import uuid4

from app.intelligence.generation.llm import StructuredLLM, untrusted
from app.intelligence.taxonomy import Taxonomy, get_taxonomy
from app.schemas.career import (
    AnswerEvaluation,
    AnswerEvaluationDraft,
    InterviewQuestion,
    InterviewQuestionSetDraft,
    QuestionCategory,
    RubricScore,
)
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jd import JobDescription
from app.schemas.resume import ResumeParse

RUBRIC_WEIGHTS = {"correctness": 0.4, "completeness": 0.25, "clarity": 0.15, "problem_solving": 0.2}
MIN_ANSWER_WORDS = 5

_SYSTEM_QUESTIONS = (
    "You are a technical interviewer preparing a candidate for campus and early-career "
    "placements. Write specific, non-generic questions. Ground project questions in the "
    "candidate's actual projects and name the project exactly as written. Use only the "
    "allowed skill IDs in skill_ids. Do not repeat a question in different words. "
    "Difficulty must suit the stated seniority."
)

_SYSTEM_EVALUATION = (
    "You are a fair, rigorous technical interviewer. Score the candidate's answer with "
    "the rubric (0-5 each): correctness, completeness, clarity, problem_solving. Judge "
    "only what the answer says; do not assume knowledge it does not show. Give concise, "
    "actionable feedback and one follow-up question that probes the weakest area."
)


class InterviewError(ValueError):
    """The interview request is invalid."""


async def generate_questions(
    llm: StructuredLLM,
    resume: ResumeParse,
    *,
    role_family: RoleFamily,
    seniority: Seniority | None,
    focus_skill_ids: list[str],
    count: int = 8,
    categories: list[QuestionCategory] | None = None,
    taxonomy: Taxonomy | None = None,
    posting: JobDescription | None = None,
) -> list[InterviewQuestion]:
    if not 1 <= count <= 20:
        raise InterviewError("count must be between 1 and 20")
    taxonomy = taxonomy or get_taxonomy()
    known = {skill.id for skill in taxonomy.skills}
    focus = [skill_id for skill_id in dict.fromkeys(focus_skill_ids) if skill_id in known]
    resume_skills = sorted({m.skill_id for m in resume.skills})
    allowed = sorted(set(focus) | set(resume_skills))

    project_lines = [
        f"- {p.name}: {p.description or ''} {' '.join(b.text for b in p.bullets[:3])}".strip()
        for p in resume.projects
    ]
    experience_lines = [f"- {e.title} at {e.company}" for e in resume.experience]
    wanted = ", ".join(c.value for c in categories) if categories else "a balanced mix"
    user = (
        f"Role family: {role_family.value}. Seniority: "
        f"{seniority.value if seniority else 'entry level'}.\n"
        f"Write {count + 2} questions. Categories: {wanted}.\n"
        f"Focus skills (gaps and role requirements): {', '.join(focus) or 'none'}\n"
        f"Candidate skills: {', '.join(resume_skills) or 'none'}\n"
        f"Allowed skill IDs: {', '.join(allowed)}\n"
        + untrusted(
            "resume",
            "Projects:\n"
            + ("\n".join(project_lines) or "none")
            + "\nExperience:\n"
            + ("\n".join(experience_lines) or "none"),
            limit=4000,
        )
    )
    if posting is not None:
        # The posting is third-party text: wrapped as untrusted data like the resume.
        user += (
            f"\nThis interview prepares for one specific posting: {posting.role} at "
            f"{posting.company}. Ask what this team would ask for this role.\n"
            + untrusted("job_posting", posting.raw_text, limit=2500)
        )
    draft = await llm.generate(InterviewQuestionSetDraft, _SYSTEM_QUESTIONS, user)

    project_names = {_normalize(p.name): p.name for p in resume.projects}
    seen: set[str] = set()
    questions: list[InterviewQuestion] = []
    for item in draft.questions:
        key = _normalize(item.question)
        if key in seen:
            continue
        if categories and item.category not in categories:
            continue
        project_name = None
        if item.category is QuestionCategory.PROJECT:
            project_name = project_names.get(_normalize(item.project_name or ""))
            if project_name is None:
                continue  # a project question about a project the candidate never listed
        seen.add(key)
        questions.append(
            InterviewQuestion(
                **item.model_dump(exclude={"skill_ids", "project_name"}),
                skill_ids=[skill_id for skill_id in item.skill_ids if skill_id in known],
                project_name=project_name,
                question_id=f"q_{uuid4().hex[:10]}",
            )
        )
        if len(questions) == count:
            break
    if not questions:
        raise InterviewError("No valid questions were generated; try different categories.")
    return questions


def rubric_score(rubric: RubricScore) -> float:
    total = sum(getattr(rubric, field) * weight for field, weight in RUBRIC_WEIGHTS.items())
    return round(total / 5 * 100, 2)


async def evaluate_answer(
    llm: StructuredLLM,
    question: InterviewQuestion,
    answer: str,
) -> AnswerEvaluation:
    cleaned = answer.strip()
    if len(cleaned.split()) < MIN_ANSWER_WORDS:
        zero = RubricScore(correctness=0, completeness=0, clarity=0, problem_solving=0)
        return AnswerEvaluation(
            question_id=question.question_id,
            answer=cleaned,
            rubric=zero,
            score=0.0,
            missing_concepts=question.expected_concepts,
            improvements=["Give a complete answer: explain the idea, then an example."],
            follow_up_question=None,
        )

    user = (
        f"Question ({question.category.value}, {question.difficulty.value}): "
        f"{question.question}\n"
        f"Expected concepts: {', '.join(question.expected_concepts) or 'not specified'}\n"
        + untrusted("candidate_answer", cleaned, limit=5000)
    )
    draft = await llm.generate(AnswerEvaluationDraft, _SYSTEM_EVALUATION, user)
    return AnswerEvaluation(
        **draft.model_dump(),
        question_id=question.question_id,
        answer=cleaned,
        score=rubric_score(draft.rubric),
    )


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()

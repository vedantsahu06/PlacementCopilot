"""Score the resume parser against the labelled benchmark corpus."""

import re
from dataclasses import dataclass, field

from app.intelligence.resume.parser import parse_resume
from app.intelligence.resume.validation import ResumeValidationError
from app.schemas.resume import ResumeParse
from tests.parser_bench.cases import CASES, Case


@dataclass
class CaseResult:
    case: Case
    checks: dict[str, bool] = field(default_factory=dict)
    confidence: float | None = None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def passed(self) -> int:
        return sum(self.checks.values())

    @property
    def total(self) -> int:
        return len(self.checks)

    def failures(self) -> list[str]:
        return [name for name, ok in self.checks.items() if not ok]


def _norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().casefold()


def _found(expected: str, values: list[str]) -> bool:
    target = _norm(expected)
    return any(target == _norm(value) or target in _norm(value) for value in values)


def score_case(case: Case) -> CaseResult:
    result = CaseResult(case)
    expected = case.expected
    try:
        parse: ResumeParse = parse_resume(case.filename, case.build(), mime_type=case.mime)
    except ResumeValidationError as exc:
        result.error = exc.code.value if hasattr(exc.code, "value") else str(exc.code)
        result.checks["error"] = expected.error == result.error
        return result
    if expected.error:
        result.checks["error"] = False
        return result

    result.confidence = parse.confidence
    result.warnings = [w.code for w in parse.warnings]
    contact = parse.contact
    if expected.name:
        result.checks["name"] = _norm(contact.name) == _norm(expected.name)
    if expected.email:
        result.checks["email"] = _norm(contact.email) == _norm(expected.email)
    if expected.phone_digits:
        digits = re.sub(r"\D", "", contact.phone or "")
        result.checks["phone"] = digits.endswith(expected.phone_digits[-10:])
    companies = [e.company for e in parse.experience]
    for company in expected.companies:
        result.checks[f"company:{company}"] = _found(company, companies)
    institutions = [e.institution for e in parse.education]
    for institution in expected.institutions:
        result.checks[f"education:{institution}"] = _found(institution, institutions)
    project_names = [p.name for p in parse.projects]
    for project in expected.projects:
        result.checks[f"project:{project}"] = _found(project, project_names)
    skill_ids = {s.skill_id for s in parse.skills}
    for skill in expected.skills:
        result.checks[f"skill:{skill}"] = skill in skill_ids
    if expected.bullets is not None:
        result.checks["bullets"] = sum(len(e.bullets) for e in parse.experience) == expected.bullets
    for code in expected.warnings:
        result.checks[f"warning:{code}"] = code in result.warnings
    if expected.needs_review is not None:
        result.checks["needs_review"] = parse.needs_review is expected.needs_review
    return result


def run_benchmark() -> list[CaseResult]:
    return [score_case(case) for case in CASES]

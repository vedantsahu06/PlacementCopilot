"""Section detection for resumes with common heading spellings."""

from dataclasses import dataclass, field

from app.intelligence.resume.normalization import is_bullet_line, normalize_heading
from app.schemas.common import ResumeSection

SECTION_ALIASES: dict[str, ResumeSection] = {
    # Summary
    "summary": ResumeSection.SUMMARY,
    "professional summary": ResumeSection.SUMMARY,
    "profile": ResumeSection.SUMMARY,
    "professional profile": ResumeSection.SUMMARY,
    "objective": ResumeSection.SUMMARY,
    "career objective": ResumeSection.SUMMARY,
    "about": ResumeSection.SUMMARY,
    "about me": ResumeSection.SUMMARY,
    # Education
    "education": ResumeSection.EDUCATION,
    "education and training": ResumeSection.EDUCATION,
    "academic background": ResumeSection.EDUCATION,
    "academics": ResumeSection.EDUCATION,
    "educational qualifications": ResumeSection.EDUCATION,
    # Experience
    "experience": ResumeSection.EXPERIENCE,
    "work experience": ResumeSection.EXPERIENCE,
    "professional experience": ResumeSection.EXPERIENCE,
    "employment history": ResumeSection.EXPERIENCE,
    "work history": ResumeSection.EXPERIENCE,
    "work": ResumeSection.EXPERIENCE,
    "employment": ResumeSection.EXPERIENCE,
    "internships": ResumeSection.EXPERIENCE,
    "internship experience": ResumeSection.EXPERIENCE,
    "experience and internships": ResumeSection.EXPERIENCE,
    "training": ResumeSection.EXPERIENCE,
    "training and experience": ResumeSection.EXPERIENCE,
    "freelance experience": ResumeSection.EXPERIENCE,
    # Projects
    "projects": ResumeSection.PROJECTS,
    "personal projects": ResumeSection.PROJECTS,
    "academic projects": ResumeSection.PROJECTS,
    "selected projects": ResumeSection.PROJECTS,
    "key projects": ResumeSection.PROJECTS,
    # Skills
    "skills": ResumeSection.SKILLS,
    "technical skills": ResumeSection.SKILLS,
    "core competencies": ResumeSection.SKILLS,
    "technologies": ResumeSection.SKILLS,
    "tech stack": ResumeSection.SKILLS,
    "tools and technologies": ResumeSection.SKILLS,
    "technical proficiencies": ResumeSection.SKILLS,
    "skills and interests": ResumeSection.SKILLS,
    # Certifications
    "certifications": ResumeSection.CERTIFICATIONS,
    "certificates": ResumeSection.CERTIFICATIONS,
    "licenses and certifications": ResumeSection.CERTIFICATIONS,
    "certifications and licenses": ResumeSection.CERTIFICATIONS,
    # Achievements
    "achievements": ResumeSection.ACHIEVEMENTS,
    "awards": ResumeSection.ACHIEVEMENTS,
    "awards and honors": ResumeSection.ACHIEVEMENTS,
    "honors": ResumeSection.ACHIEVEMENTS,
    "accomplishments": ResumeSection.ACHIEVEMENTS,
    "publications": ResumeSection.ACHIEVEMENTS,
    # Contact
    "contact": ResumeSection.CONTACT,
    "contact information": ResumeSection.CONTACT,
    "personal details": ResumeSection.CONTACT,
}

REQUIRED_SECTIONS: tuple[ResumeSection, ...] = (
    ResumeSection.EDUCATION,
    ResumeSection.EXPERIENCE,
    ResumeSection.SKILLS,
)


@dataclass
class DetectedSections:
    prelude: list[str] = field(default_factory=list)
    sections: dict[ResumeSection, list[str]] = field(default_factory=dict)

    def lines(self, section: ResumeSection) -> list[str]:
        return self.sections.get(section, [])

    def text(self, section: ResumeSection) -> str:
        return "\n".join(self.lines(section)).strip()

    def contact_lines(self) -> list[str]:
        return [*self.prelude, *self.lines(ResumeSection.CONTACT)]

    def has_content(self, section: ResumeSection) -> bool:
        return any(line.strip() for line in self.lines(section))

    def missing_required(self) -> tuple[ResumeSection, ...]:
        return tuple(section for section in REQUIRED_SECTIONS if not self.has_content(section))


def detect_heading(line: str) -> ResumeSection | None:
    if not line or is_bullet_line(line):
        return None
    normalized = normalize_heading(line)
    if not normalized:
        return None
    return SECTION_ALIASES.get(normalized)


def detect_sections(normalized_text: str) -> DetectedSections:
    result = DetectedSections()
    current: ResumeSection | None = None

    for line in normalized_text.splitlines():
        heading = detect_heading(line)
        if heading is not None:
            current = heading
            result.sections.setdefault(heading, [])
            continue
        if current is None:
            result.prelude.append(line)
        else:
            result.sections[current].append(line)

    return result

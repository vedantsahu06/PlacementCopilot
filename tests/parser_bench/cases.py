"""Labelled resume corpus for the parser benchmark.

Every resume is synthetic (example.com addresses, made-up people) and generated in code,
so the corpus needs no binary fixtures and holds no personal data. Each case states the
ground truth that a correct parse must contain; `scripts.bench_parser` scores the parser
against it and `tests/test_parser_benchmark.py` guards the results.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from tests.file_factories import make_docx, make_layout_pdf, make_pdf

FIXTURES = Path(__file__).parents[1] / "fixtures" / "resumes"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@dataclass(frozen=True)
class Expected:
    name: str | None = None
    email: str | None = None
    phone_digits: str | None = None
    companies: tuple[str, ...] = ()
    institutions: tuple[str, ...] = ()
    projects: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    bullets: int | None = None  # total experience bullets
    warnings: tuple[str, ...] = ()
    needs_review: bool | None = None
    error: str | None = None  # a validation error code instead of a parse


@dataclass(frozen=True)
class Case:
    case_id: str
    layout: str
    filename: str
    build: Callable[[], bytes]
    expected: Expected
    mime: str | None = None
    notes: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)


def _classic() -> str:
    return (FIXTURES / "backend_junior.txt").read_text(encoding="utf-8")


CLASSIC = Expected(
    name="Arjun Mehta",
    email="arjun.mehta@example.com",
    phone_digits="919876543210",
    companies=("Acme Cloud", "Self-employed"),
    institutions=("Vellore Institute of Technology",),
    projects=("Placement Copilot", "Smart Attendance System"),
    skills=("python", "fastapi", "postgresql", "docker", "aws", "react", "redis"),
    needs_review=False,
)

VARIANT_HEADINGS = """Priya Raman
priya.raman@example.com  ·  (+91) 90000 11122  ·  Pune, India

Professional Summary
Data engineer who builds batch and streaming pipelines.

Work History
Data Engineer | Northwind Analytics | Pune | 06/2023 – Present
• Designed Airflow DAGs that load 40 GB of events a day into Snowflake.
• Cut warehouse spend by 22% by partitioning dbt models.
Junior Data Analyst | Contoso Retail | Mumbai | 07/2021 – 05/2023
• Automated weekly sales reports with Python and Pandas.

Academic Background
M.Sc. Data Science — University of Pune — 2019 - 2021

Technical Skills
Python, SQL, Apache Spark, Airflow, dbt, Snowflake, Kafka, Pandas

Personal Projects
Streaming Fraud Monitor
• Built a Kafka and Spark Structured Streaming job that flags suspicious payments.
"""

FRESHER_NO_EXPERIENCE = """Rohan Das
rohan.das@example.com | +91 91234 56789 | Kolkata

EDUCATION
B.E. in Information Technology, Jadavpur University, 2021 - 2025
CGPA: 9.1/10

PROJECTS
Campus Marketplace
- Built a Django and PostgreSQL marketplace used by 300 students.
Chess Engine
- Wrote a C++ engine with alpha-beta pruning and a UCI interface.

SKILLS
C++, Python, Django, PostgreSQL, Git, Linux
"""

LEFT_COLUMN = [
    "MEERA NAIR",
    "meera.nair@example.com",
    "+91 99887 76655",
    "Chennai, India",
    "",
    "SKILLS",
    "Java, Spring Boot",
    "Kubernetes, Docker",
    "PostgreSQL, Kafka",
    "",
    "EDUCATION",
    "B.Tech Computer Science",
    "Anna University",
    "2016 - 2020",
]
RIGHT_COLUMN = [
    "",
    "",
    "",
    "",
    "",
    "EXPERIENCE",
    "Software Engineer, Globex Payments, Chennai, Jul 2020 - Present",
    "- Built Spring Boot services handling 2M payments a day.",
    "- Moved 14 services to Kubernetes with zero downtime.",
    "",
    "PROJECTS",
    "Ledger Reconciler",
    "- Kafka consumer that reconciles ledgers nightly.",
    "",
]


def _two_column_pdf() -> bytes:
    items: list[tuple[float, float, str]] = []
    y = 760.0
    for left, right in zip(LEFT_COLUMN, RIGHT_COLUMN, strict=True):
        if left:
            items.append((40.0, y, left))
        if right:
            items.append((250.0, y, right))
        y -= 14.0
    return make_layout_pdf([items])


def _long_resume() -> str:
    jobs = []
    for index in range(1, 7):
        jobs.append(
            f"Senior Software Engineer, Company{index} Labs, Hyderabad, "
            f"Jan {2010 + index} - Dec {2011 + index}\n"
            + "\n".join(
                f"- Led migration {n} of a Go and gRPC service to AWS, cutting cost by {n}0%."
                for n in range(1, 7)
            )
        )
    return (
        "Kabir Shah\nkabir.shah@example.com | +91 98111 22233 | Hyderabad\n\n"
        "SUMMARY\nPlatform engineer with fifteen years of backend experience.\n\n"
        "EXPERIENCE\n" + "\n\n".join(jobs) + "\n\n"
        "EDUCATION\nB.Tech Electrical Engineering, IIT Bombay, 2005 - 2009\n\n"
        "SKILLS\nGo, gRPC, AWS, Terraform, Kubernetes, PostgreSQL\n"
    )


def _long_pdf() -> bytes:
    lines = _long_resume().splitlines()
    pages = [lines[i : i + 45] for i in range(0, len(lines), 45)]
    return make_layout_pdf(
        [[(50.0, 760.0 - 14.0 * row, text) for row, text in enumerate(page)] for page in pages]
    )


def _table_docx() -> bytes:
    """Contact details in a two-by-two table at the top, as many templates do."""

    from io import BytesIO

    from docx import Document

    document = Document()
    table = document.add_table(rows=2, cols=2)
    for row, values in enumerate(
        [["Ananya Iyer", "ananya.iyer@example.com"], ["+91 97000 12345", "Bengaluru"]]
    ):
        for column, value in enumerate(values):
            table.cell(row, column).text = value
    for line in (
        "EXPERIENCE\n"
        "Frontend Developer, Initech, Bengaluru, Mar 2022 - Present\n"
        "- Rebuilt the checkout in React and TypeScript, lifting conversion by 9%.\n\n"
        "EDUCATION\nBCA, Christ University, 2018 - 2021\n\n"
        "SKILLS\nReact, TypeScript, Next.js, Tailwind CSS, Jest\n"
    ).splitlines():
        document.add_paragraph(line)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _header_docx() -> bytes:
    from io import BytesIO

    from docx import Document

    document = Document()
    header = document.sections[0].header.paragraphs[0]
    header.text = "Vikram Rao | vikram.rao@example.com | +91 95555 44433"
    for line in (
        "EXPERIENCE\n"
        "DevOps Engineer, Umbrella Systems, Noida, Aug 2021 - Present\n"
        "- Automated deployments with Terraform and GitHub Actions for 30 services.\n\n"
        "EDUCATION\nB.Tech, Delhi Technological University, 2017 - 2021\n\n"
        "SKILLS\nTerraform, AWS, Docker, Kubernetes, Linux, Bash\n"
    ).splitlines():
        document.add_paragraph(line)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _right_aligned_dates_pdf() -> bytes:
    """Single column with dates flush right: a common layout that is NOT two columns."""

    rows: list[tuple[str, str | None]] = [
        ("Sara Khan", None),
        ("sara.khan@example.com | +91 93333 22211 | Jaipur", None),
        ("", None),
        ("EXPERIENCE", None),
        ("Backend Developer, Hooli, Jaipur", "May 2023 - Present"),
        ("- Built Node.js and Express APIs serving 1M requests a day.", None),
        ("Software Engineer Intern, Pied Piper, Remote", "Jan 2022 - Jun 2022"),
        ("- Added Redis caching to the compression service.", None),
        ("Teaching Assistant, Rajasthan Technical University, Kota", "Aug 2021 - Dec 2021"),
        ("- Ran weekly data-structures labs for 60 students.", None),
        ("", None),
        ("EDUCATION", None),
        ("B.Tech Computer Science, Rajasthan Technical University", "2019 - 2023"),
        ("", None),
        ("SKILLS", None),
        ("Node.js, Express, MongoDB, Redis, Docker, JavaScript", None),
    ]
    items: list[tuple[float, float, str]] = []
    for index, (text, date) in enumerate(rows):
        y = 760.0 - 14.0 * index
        if text:
            items.append((50.0, y, text))
        if date:
            items.append((560.0 - 5.0 * len(date), y, date))
    return make_layout_pdf([items])


def _scanned_pdf() -> bytes:
    # A page with no text layer, as a scanner would produce.
    return make_layout_pdf([[]])


def _corrupt_pdf() -> bytes:
    return b"%PDF-1.4\n" + bytes(range(256)) * 8


def _corrupt_docx() -> bytes:
    return b"PK\x03\x04" + b"\x00garbage" * 64


CASES: list[Case] = [
    Case("classic-docx", "single column", "classic.docx", lambda: make_docx(_classic()), CLASSIC,
         DOCX_MIME),
    Case("classic-pdf", "single column", "classic.pdf", lambda: make_pdf(_classic()), CLASSIC),
    Case(
        "variant-headings-docx",
        "alternate headings, bullets and dates",
        "variant.docx",
        lambda: make_docx(VARIANT_HEADINGS),
        Expected(
            name="Priya Raman",
            email="priya.raman@example.com",
            phone_digits="919000011122",
            companies=("Northwind Analytics", "Contoso Retail"),
            institutions=("University of Pune",),
            projects=("Streaming Fraud Monitor",),
            skills=("python", "sql", "spark", "airflow", "dbt", "snowflake", "kafka", "pandas"),
        ),
        DOCX_MIME,
    ),
    Case(
        "table-contact-docx",
        "contact in a table",
        "table.docx",
        _table_docx,
        Expected(
            name="Ananya Iyer",
            email="ananya.iyer@example.com",
            phone_digits="919700012345",
            companies=("Initech",),
            institutions=("Christ University",),
            skills=("react", "typescript", "nextjs", "jest"),
        ),
        DOCX_MIME,
    ),
    Case(
        "header-contact-docx",
        "contact in the page header",
        "header.docx",
        _header_docx,
        Expected(
            name="Vikram Rao",
            email="vikram.rao@example.com",
            phone_digits="919555544433",
            companies=("Umbrella Systems",),
            institutions=("Delhi Technological University",),
            skills=("terraform", "aws", "docker", "kubernetes", "linux"),
        ),
        DOCX_MIME,
    ),
    Case(
        "two-column-pdf",
        "two columns side by side",
        "two-column.pdf",
        _two_column_pdf,
        Expected(
            name="Meera Nair",
            email="meera.nair@example.com",
            phone_digits="919988776655",
            companies=("Globex Payments",),
            institutions=("Anna University",),
            skills=("java", "spring_boot", "kubernetes", "docker", "postgresql", "kafka"),
            needs_review=True,
        ),
        notes="Side-by-side text interleaves; the parser must at least flag it for review.",
    ),
    Case(
        "fresher-no-experience-docx",
        "missing experience section",
        "fresher.docx",
        lambda: make_docx(FRESHER_NO_EXPERIENCE),
        Expected(
            name="Rohan Das",
            email="rohan.das@example.com",
            phone_digits="919123456789",
            institutions=("Jadavpur University",),
            projects=("Campus Marketplace", "Chess Engine"),
            skills=("cpp", "python", "django", "postgresql", "git", "linux"),
            warnings=("MISSING_SECTION:experience",),
            needs_review=True,
        ),
        DOCX_MIME,
    ),
    Case(
        "long-multipage-pdf",
        "three pages, six roles",
        "long.pdf",
        _long_pdf,
        Expected(
            name="Kabir Shah",
            email="kabir.shah@example.com",
            phone_digits="919811122233",
            companies=tuple(f"Company{i} Labs" for i in range(1, 7)),
            institutions=("IIT Bombay",),
            skills=("go", "grpc", "aws", "terraform", "kubernetes", "postgresql"),
            bullets=36,
        ),
        notes="One role's bullets cross a page break.",
    ),
    Case(
        "right-aligned-dates-pdf",
        "single column, dates flush right",
        "right-dates.pdf",
        _right_aligned_dates_pdf,
        Expected(
            name="Sara Khan",
            email="sara.khan@example.com",
            phone_digits="919333322211",
            companies=("Hooli", "Pied Piper", "Rajasthan Technical University"),
            institutions=("Rajasthan Technical University",),
            skills=("nodejs", "express", "mongodb", "redis", "docker", "javascript"),
        ),
        notes="Must not be mistaken for a two-column layout.",
    ),
    Case(
        "scanned-pdf",
        "image only, no text layer",
        "scanned.pdf",
        _scanned_pdf,
        Expected(warnings=("SCANNED_PDF",), needs_review=True),
    ),
    Case("corrupt-pdf", "corrupt file", "corrupt.pdf", _corrupt_pdf,
         Expected(error="CORRUPT_FILE")),
    Case("corrupt-docx", "corrupt file", "corrupt.docx", _corrupt_docx,
         Expected(error="CORRUPT_FILE"), DOCX_MIME),
]  # fmt: skip

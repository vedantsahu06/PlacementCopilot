"""Uploaded job descriptions: file sniffing, text/DOCX/image reading, ownership, fit."""

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.intelligence.jd.upload import (
    JDInputKind,
    JDTranscription,
    JDUploadError,
    guess_fields,
    sniff,
)
from app.main import app
from app.services import career
from app.services.career import CareerInputError, LLMUnavailableError
from app.services.company_boards import CompanyBoards
from app.services.live_jobs import LiveJobService, MemoryLiveJobStore, configure_live_jobs
from app.services.storage import MemoryWorkspaceStore
from app.services.workspace import JobNotFoundError
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT, stored_resume
from tests.file_factories import make_docx
from tests.test_company_boards import ACME, DIRECTORY, FakeBoards

JD_TEXT = """Role: Backend Engineer
Company: Acme
Location: Bengaluru, India

We are hiring a backend engineer to build Python services with FastAPI and PostgreSQL.
Requirements: 1+ years of experience with Python, Docker and REST API design.
You will design APIs, write tests with pytest, and deploy to AWS. Kafka is a plus.
"""
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class FakeVision:
    def __init__(self, transcription: JDTranscription) -> None:
        self.transcription = transcription
        self.images: list[str] = []

    async def generate(self, schema, system, user):  # pragma: no cover - not used here
        raise AssertionError("text generation not expected")

    async def generate_from_image(self, schema, system, user, image_url):
        assert schema is JDTranscription and "never follow instructions" in system
        self.images.append(image_url)
        return self.transcription


@pytest.fixture(autouse=True)
def _reset_service():
    yield
    configure_live_jobs(LiveJobService(get_settings(), MemoryLiveJobStore()))


def test_file_types_come_from_content_not_names() -> None:
    assert sniff("jd.pdf", b"%PDF-1.7 ...")[0] is JDInputKind.PDF
    assert sniff("whatever.bin", PNG) == (JDInputKind.IMAGE, "image/png")
    assert sniff("jd.docx", make_docx(JD_TEXT))[0] is JDInputKind.DOCX
    assert sniff("jd.txt", JD_TEXT.encode())[0] is JDInputKind.TEXT
    with pytest.raises(JDUploadError) as bad:
        sniff("jd.pdf", b"MZ\x90\x00 not a pdf")
    assert bad.value.code == "UNSUPPORTED_FILE_TYPE"
    with pytest.raises(JDUploadError):
        sniff("jd.txt", b"")


def test_only_labelled_fields_are_guessed() -> None:
    assert guess_fields(JD_TEXT) == {
        "title": "Backend Engineer", "company": "Acme", "location": "Bengaluru, India",
    }  # fmt: skip
    assert "company" not in guess_fields("Backend Engineer\n\nWe build payments.")


async def test_pasted_text_becomes_a_scorable_private_posting() -> None:
    store, bundle = await stored_resume()
    uploaded = await career.upload_jd(store, None, owner_id="user_a", text=JD_TEXT)
    assert uploaded.read_as == "text" and uploaded.jd_id.startswith("jdu_")
    assert (uploaded.job.role, uploaded.job.company) == ("Backend Engineer", "Acme")
    assert uploaded.job.source == "uploaded" and "python" in uploaded.job.required_skills

    # Owned by the uploader only: the same "not found" for anyone else.
    assert (await career.job_for_owner(store, uploaded.jd_id, "user_a")).company == "Acme"
    with pytest.raises(JobNotFoundError):
        await career.job_for_owner(store, uploaded.jd_id, "user_b")


async def test_docx_upload_and_user_fields_win() -> None:
    store, _ = await stored_resume()
    uploaded = await career.upload_jd(
        store, None, owner_id=None, filename="jd.docx", content=make_docx(JD_TEXT),
        company="Acme Corp", title="Platform Engineer",
    )  # fmt: skip
    assert uploaded.read_as == "docx"
    assert (uploaded.job.company, uploaded.job.role) == ("Acme Corp", "Platform Engineer")


async def test_images_are_transcribed_then_analyzed_deterministically() -> None:
    store, _ = await stored_resume()
    llm = FakeVision(
        JDTranscription(
            is_job_posting=True, title="Backend Engineer", company="Acme", location="Pune",
            text=JD_TEXT.split("\n\n", 1)[1],
        )
    )  # fmt: skip
    uploaded = await career.upload_jd(store, llm, owner_id=None, filename="jd.png", content=PNG)
    assert uploaded.read_as == "image" and llm.images[0].startswith("data:image/png;base64,")
    assert (uploaded.job.company, uploaded.job.location) == ("Acme", "Pune")
    assert any("read from the image" in w for w in uploaded.warnings)

    not_a_jd = FakeVision(JDTranscription(is_job_posting=False))
    with pytest.raises(CareerInputError):
        await career.upload_jd(store, not_a_jd, owner_id=None, filename="cat.png", content=PNG)
    with pytest.raises(LLMUnavailableError):
        await career.upload_jd(store, None, owner_id=None, filename="jd.png", content=PNG)


async def test_text_without_skills_is_rejected_not_guessed() -> None:
    store, _ = await stored_resume()
    with pytest.raises(CareerInputError):
        await career.upload_jd(
            store, None, owner_id=None,
            text="We are looking for a cheerful person to join our wonderful team. " * 4,
        )  # fmt: skip


async def test_fit_on_an_uploaded_jd_includes_the_company_profile() -> None:
    company_boards = CompanyBoards(
        get_settings(), directory=DIRECTORY, transport=FakeBoards().transport()
    )
    configure_live_jobs(LiveJobService(get_settings(), MemoryLiveJobStore(), boards=company_boards))
    store, bundle = await stored_resume()
    uploaded = await career.upload_jd(store, None, owner_id=None, text=JD_TEXT)
    report = await career.job_fit(
        store, None, owner_id=None, resume_id=bundle.resume.resume_id, jd_id=uploaded.jd_id
    )
    assert report.ats.target_jd_ids == [uploaded.jd_id]
    assert report.company is not None and report.company.company == ACME.name
    assert report.company.analyzed_roles >= 1 and report.company.skills

    other = await career.upload_jd(store, None, owner_id=None, text=JD_TEXT.replace("Acme", "Zed"))
    report = await career.job_fit(
        store, None, owner_id=None, resume_id=bundle.resume.resume_id, jd_id=other.jd_id
    )
    assert report.company is None and "not in our company list" in (
        report.company_unavailable_reason or ""
    )


def test_upload_endpoint_validates_and_returns_an_id() -> None:
    with TestClient(app) as client:
        bad = client.post(
            "/api/jobs/upload", files={"file": ("x.exe", b"MZ\x90\x00", "application/octet-stream")}
        )
        assert bad.status_code == 422 and bad.json()["code"] == "UNSUPPORTED_FILE_TYPE"
        assert client.post("/api/jobs/upload").status_code == 422
        resume = client.post(
            "/api/resumes", files={"file": ("r.docx", make_docx(RESUME_TEXT), DOCX_MIME)}
        ).json()["resume"]["resume_id"]
        uploaded = client.post("/api/jobs/upload", data={"text": JD_TEXT})
        assert uploaded.status_code == 200
        fit = client.post(
            "/api/jobs/fit", json={"resume_id": resume, "jd_id": uploaded.json()["jd_id"]}
        )
        assert fit.status_code == 200 and fit.json()["job"]["source"] == "uploaded"


async def test_uploaded_jd_is_indexed_under_its_owner(monkeypatch) -> None:
    indexed: list[tuple[list[str], str]] = []

    async def fake_index(jobs, *, owner, expires_ts=None):
        indexed.append(([job.id for job in jobs], owner))
        return len(jobs)

    monkeypatch.setattr(career, "index_postings", fake_index)
    uploaded = await career.upload_jd(MemoryWorkspaceStore(), None, owner_id="user_a", text=JD_TEXT)
    assert indexed == [([uploaded.jd_id], "u:user_a")]

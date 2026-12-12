"""Company career pages hosted on Greenhouse, Lever and Ashby: parsing only.

Each platform exposes a public, unauthenticated JSON feed of a company's openings:

* Greenhouse  https://boards-api.greenhouse.io/v1/boards/<slug>/jobs   (detail: /jobs/<id>)
* Lever       https://api.lever.co/v0/postings/<slug>?mode=json
* Ashby       https://api.ashbyhq.com/posting-api/job-board/<slug>

Listings are parsed into light ``BoardPosting`` records; turning one into a scored
``JobDescription`` goes through the same ``build_job`` as every other source.
"""

import html
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import NonEmptyStr, SchemaModel

ATS = Literal["greenhouse", "lever", "ashby"]
DIRECTORY_PATH = Path(__file__).resolve().parents[3] / "data" / "companies" / "boards.json"

_LEGAL_SUFFIX = re.compile(
    r"\b(private|pvt|limited|ltd|inc|llc|technologies|technology|software|solutions|"
    r"services|india|labs|corp|corporation|co)\b\.?",
    re.I,
)


class Company(SchemaModel):
    name: NonEmptyStr
    ats: ATS
    slug: NonEmptyStr
    aliases: list[str] = Field(default_factory=list)

    @property
    def board_url(self) -> str:
        return {
            "greenhouse": f"https://job-boards.greenhouse.io/{self.slug}",
            "lever": f"https://jobs.lever.co/{self.slug}",
            "ashby": f"https://jobs.ashbyhq.com/{self.slug}",
        }[self.ats]

    @property
    def listing_url(self) -> str:
        return {
            "greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{self.slug}/jobs",
            "lever": f"https://api.lever.co/v0/postings/{self.slug}?mode=json",
            "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{self.slug}",
        }[self.ats]

    def detail_url(self, posting_id: str) -> str:
        return f"https://boards-api.greenhouse.io/v1/boards/{self.slug}/jobs/{posting_id}"


@dataclass(frozen=True)
class BoardPosting:
    company: Company
    posting_id: str
    title: str
    location: str
    url: str
    apply_url: str | None
    posted_at: datetime | None
    remote: bool
    # Greenhouse listings omit the description; it is fetched per posting on demand.
    description: str | None


def normalize_company_name(name: str) -> str:
    cleaned = _LEGAL_SUFFIX.sub(" ", name.casefold())
    return re.sub(r"[^a-z0-9]+", " ", cleaned).strip()


@lru_cache(maxsize=1)
def load_directory(path: Path = DIRECTORY_PATH) -> tuple[Company, ...]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return tuple(Company.model_validate(item) for item in document["companies"])


def find_company(name: str, directory: tuple[Company, ...] | None = None) -> Company | None:
    """Directory entry for a company name as written in a posting ("Razorpay Software
    Private Limited" → Razorpay). Exact match on normalized names, no fuzzy guessing."""

    wanted = normalize_company_name(name)
    if not wanted:
        return None
    for company in directory if directory is not None else load_directory():
        names = [company.name, company.slug, *company.aliases]
        if wanted in {normalize_company_name(n) for n in names}:
            return company
    return None


def _datetime(value: Any) -> datetime | None:
    if isinstance(value, int | float):  # Lever: epoch milliseconds
        return datetime.fromtimestamp(value / 1000, tz=UTC)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def greenhouse_content(payload: dict[str, Any]) -> str:
    """Greenhouse returns the description as HTML-escaped HTML."""

    return html.unescape(str(payload.get("content") or ""))


def parse_listing(company: Company, payload: Any) -> list[BoardPosting]:
    if company.ats == "greenhouse":
        items = payload.get("jobs", []) if isinstance(payload, dict) else []
        return [
            BoardPosting(
                company=company,
                posting_id=str(item["id"]),
                title=str(item.get("title") or ""),
                location=str((item.get("location") or {}).get("name") or ""),
                url=str(item.get("absolute_url") or company.board_url),
                apply_url=item.get("absolute_url"),
                posted_at=_datetime(item.get("first_published") or item.get("updated_at")),
                remote="remote" in str(item.get("location")).casefold(),
                description=greenhouse_content(item) if item.get("content") else None,
            )
            for item in items
            if isinstance(item, dict) and item.get("id")
        ]
    if company.ats == "lever":
        items = payload if isinstance(payload, list) else []
        postings = []
        for item in items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            categories = item.get("categories") or {}
            places = categories.get("allLocations") or [categories.get("location") or ""]
            sections = [
                f"{section.get('text', '')}\n{section.get('content', '')}"
                for section in item.get("lists") or []
                if isinstance(section, dict)
            ]
            description = "\n\n".join(
                part
                for part in [
                    str(item.get("descriptionPlain") or ""),
                    *sections,
                    str(item.get("additionalPlain") or ""),
                ]
                if part.strip()
            )
            postings.append(
                BoardPosting(
                    company=company,
                    posting_id=str(item["id"]),
                    title=str(item.get("text") or ""),
                    location=", ".join(str(p) for p in places if p),
                    url=str(item.get("hostedUrl") or company.board_url),
                    apply_url=item.get("applyUrl") or item.get("hostedUrl"),
                    posted_at=_datetime(item.get("createdAt")),
                    remote=item.get("workplaceType") == "remote",
                    description=description,
                )
            )
        return postings
    items = payload.get("jobs", []) if isinstance(payload, dict) else []
    postings = []
    for item in items:
        if not isinstance(item, dict) or not item.get("id") or item.get("isListed") is False:
            continue
        places = [str(item.get("location") or "")] + [
            str(extra.get("location") or "")
            for extra in item.get("secondaryLocations") or []
            if isinstance(extra, dict)
        ]
        postings.append(
            BoardPosting(
                company=company,
                posting_id=str(item["id"]),
                title=str(item.get("title") or ""),
                location=", ".join(p for p in places if p),
                url=str(item.get("jobUrl") or company.board_url),
                apply_url=item.get("applyUrl") or item.get("jobUrl"),
                posted_at=_datetime(item.get("publishedAt")),
                remote=bool(item.get("isRemote")) or item.get("workplaceType") == "Remote",
                description=str(item.get("descriptionPlain") or item.get("descriptionHtml") or ""),
            )
        )
    return postings

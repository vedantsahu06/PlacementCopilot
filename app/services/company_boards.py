"""Fetch, cache and search company career pages; build company skill profiles.

Listings are cached in process memory (default 6 h): they are public, change slowly,
and a company's board is fetched at most once per window however many users search.
"""

import asyncio
import logging
import re
from collections import Counter
from datetime import UTC, datetime, timedelta

import httpx

from app.config import Settings
from app.intelligence.jd.company_boards import (
    BoardPosting,
    Company,
    find_company,
    greenhouse_content,
    load_directory,
    parse_listing,
)
from app.intelligence.jd.live import build_job, family_from_title, is_tech_title, live_job_id
from app.intelligence.taxonomy import load_taxonomy
from app.schemas.common import RoleFamily
from app.schemas.jd import JobDescription
from app.schemas.jobs import CompanyProfile, CompanyRole, CompanySkill, JobSearchRequest

logger = logging.getLogger(__name__)

_COUNTRY_PLACES = {
    "in": re.compile(
        r"india|bengaluru|bangalore|mumbai|pune|hyderabad|delhi|gurgaon|gurugram|noida|"
        r"chennai|kolkata|ahmedabad|jaipur|kochi|indore|chandigarh|coimbatore|mysuru|mysore|"
        r"thiruvananthapuram|trivandrum|vadodara|nagpur|lucknow|bhubaneswar",
        re.I,
    )
}
_WORLDWIDE = re.compile(r"anywhere|worldwide|global|apac|asia", re.I)
_CITY_ALIASES = [
    {"bengaluru", "bangalore"},
    {"gurugram", "gurgaon"},
    {"mumbai", "bombay"},
    {"chennai", "madras"},
    {"kolkata", "calcutta"},
    {"delhi", "new delhi", "ncr"},
    {"mysuru", "mysore"},
    {"thiruvananthapuram", "trivandrum"},
]
# Words that say nothing about which postings fit ("python backend developer" → python).
_GENERIC = {
    "developer", "engineer", "engineering", "software", "senior", "junior", "sr", "jr",
    "sde", "role", "roles", "job", "jobs", "and", "the", "in", "for", "of", "a", "an",
    "intern", "internship", "lead", "staff", "principal", "associate", "remote", "i", "ii",
    "iii", "backend", "frontend", "fullstack", "full", "stack", "end", "back", "front",
}  # fmt: skip
MAX_DETAIL_FETCHES = 25
PROFILE_ROLES = 15


class BoardFetchError(RuntimeError):
    pass


def _city_terms(location: str) -> set[str]:
    wanted = location.split(",")[0].strip().casefold()
    for group in _CITY_ALIASES:
        if wanted in group:
            return group
    return {wanted} if wanted else set()


def _title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.casefold()).strip()


def query_terms(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9+#.]+", text.casefold()) if w not in _GENERIC]


class CompanyBoards:
    def __init__(
        self,
        settings: Settings,
        directory: tuple[Company, ...] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.directory = directory if directory is not None else load_directory()
        self.ttl = timedelta(hours=settings.company_board_cache_hours)
        self.places = _COUNTRY_PLACES.get(settings.jsearch_country.casefold())
        self._transport = transport
        self._listings: dict[str, tuple[datetime, list[BoardPosting]]] = {}
        self._descriptions: dict[str, str] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._gate = asyncio.Semaphore(8)

    def find(self, name: str) -> Company | None:
        return find_company(name, self.directory)

    def _in_country(self, posting: BoardPosting) -> bool:
        if self.places is None:
            return True
        if self.places.search(posting.location):
            return True
        return posting.remote and (
            not posting.location.strip()
            or posting.location.strip().casefold() == "remote"
            or bool(_WORLDWIDE.search(posting.location))
        )

    async def _get_json(self, url: str) -> object:
        async with self._gate:
            try:
                async with httpx.AsyncClient(timeout=20, transport=self._transport) as client:
                    response = await client.get(url, headers={"Accept": "application/json"})
            except httpx.HTTPError as exc:
                raise BoardFetchError(type(exc).__name__) from exc
        if response.status_code != 200:
            raise BoardFetchError(f"HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise BoardFetchError("invalid JSON") from exc

    async def listing(self, company: Company) -> list[BoardPosting]:
        """Openings in the configured country (cached)."""

        lock = self._locks.setdefault(company.slug, asyncio.Lock())
        async with lock:
            cached = self._listings.get(company.slug)
            if cached and cached[0] > datetime.now(UTC):
                return cached[1]
            payload = await self._get_json(company.listing_url)
            postings = [p for p in parse_listing(company, payload) if self._in_country(p)]
            self._listings[company.slug] = (datetime.now(UTC) + self.ttl, postings)
            logger.info(
                "company_boards.listing company=%s postings=%s", company.slug, len(postings)
            )
            return postings

    async def description(self, posting: BoardPosting) -> str:
        if posting.description is not None:
            return posting.description
        key = f"{posting.company.slug}:{posting.posting_id}"
        if key not in self._descriptions:
            payload = await self._get_json(posting.company.detail_url(posting.posting_id))
            if len(self._descriptions) > 5000:
                self._descriptions.clear()
            self._descriptions[key] = greenhouse_content(
                payload if isinstance(payload, dict) else {}
            )
        return self._descriptions[key]

    async def to_job(
        self,
        posting: BoardPosting,
        *,
        family_hint: RoleFamily | None = None,
        profiles: dict[RoleFamily, set[str]] | None = None,
    ) -> JobDescription | None:
        try:
            description = await self.description(posting)
        except BoardFetchError as exc:
            logger.warning(
                "company_boards.detail_failed company=%s reason=%s", posting.company.slug, exc
            )
            return None
        company = posting.company
        return build_job(
            job_id=live_job_id(f"{company.ats}:{company.slug}:{posting.posting_id}"),
            title=posting.title,
            company=company.name,
            description=description,
            taxonomy=load_taxonomy(),
            location=posting.location or ("Remote" if posting.remote else "Not specified"),
            url=posting.url,
            apply_url=posting.apply_url,
            source="company",
            remote=posting.remote,
            publisher=f"{company.name} careers",
            posted_at=posting.posted_at,
            family_hint=family_hint,
            family_profiles=profiles,
        )

    async def _all_listings(self) -> tuple[list[BoardPosting], list[str]]:
        results = await asyncio.gather(
            *(self.listing(company) for company in self.directory), return_exceptions=True
        )
        postings: list[BoardPosting] = []
        failed: list[str] = []
        for company, result in zip(self.directory, results, strict=True):
            if isinstance(result, BaseException):
                logger.warning("company_boards.listing_failed company=%s", company.slug)
                failed.append(company.name)
            else:
                postings.extend(result)
        return postings, failed

    async def search(
        self,
        request: JobSearchRequest,
        profiles: dict[RoleFamily, set[str]] | None = None,
    ) -> tuple[list[JobDescription], list[str]]:
        """Openings across every listed company that fit the request.

        Titles decide the role (same family as the request); any other query words,
        such as a language, must appear in the posting text.
        """

        family = request.role_family or family_from_title(request.text)
        terms = query_terms(request.text)
        cities = _city_terms(request.location or "")
        postings, failed = await self._all_listings()

        candidates = []
        for posting in postings:
            if request.remote_only and not posting.remote:
                continue
            if cities and not posting.remote:
                place = posting.location.casefold()
                if not any(city in place for city in cities):
                    continue
            if not is_tech_title(posting.title):
                continue
            title_family = family_from_title(posting.title)
            if family is not None:
                if title_family != family:
                    continue
            elif not any(term in posting.title.casefold() for term in terms):
                continue
            candidates.append(posting)
        epoch = datetime.min.replace(tzinfo=UTC)
        candidates.sort(key=lambda p: p.posted_at or epoch, reverse=True)

        built = await asyncio.gather(
            *(
                self.to_job(posting, family_hint=family, profiles=profiles)
                for posting in candidates[:MAX_DETAIL_FETCHES]
            )
        )
        jobs = [
            job
            for job in built
            if job is not None
            and all(term in f"{job.role} {job.raw_text}".casefold() for term in terms)
        ]
        return jobs[: request.limit], failed

    async def profile(
        self,
        company: Company,
        family: RoleFamily,
        resume_skills: set[str],
        exclude_id: str | None = None,
        exclude_title: str | None = None,
    ) -> CompanyProfile:
        """Skills across the company's *other* open roles in the same field."""

        postings = await self.listing(company)
        skip = _title_key(exclude_title or "")
        same_field = [
            p for p in postings if is_tech_title(p.title) and family_from_title(p.title) == family
        ]
        built = await asyncio.gather(
            *(self.to_job(p, family_hint=family) for p in same_field[:PROFILE_ROLES])
        )
        jobs = [
            job
            for job in built
            if job is not None and job.id != exclude_id and _title_key(job.role) != skip
        ]
        return company_profile(
            company.name,
            "career_page",
            jobs,
            resume_skills,
            open_roles=len(postings),
            board_url=company.board_url,
        )


def company_profile(
    name: str,
    source: str,
    jobs: list[JobDescription],
    resume_skills: set[str],
    *,
    open_roles: int,
    board_url: str | None = None,
    top: int = 12,
) -> CompanyProfile:
    """Skills the company keeps asking for across ``jobs`` (required or preferred)."""

    taxonomy = load_taxonomy()
    counts: Counter[str] = Counter()
    for job in jobs:
        counts.update(set(job.requirements.required_skills + job.requirements.preferred_skills))
    total = max(len(jobs), 1)
    skills = [
        CompanySkill(
            skill_id=skill_id,
            name=taxonomy.by_id[skill_id].name if skill_id in taxonomy.by_id else skill_id,
            share=round(count / total, 2),
            you_have=skill_id in resume_skills,
        )
        for skill_id, count in counts.most_common()
        if count >= 2 or len(jobs) == 1
    ][:top]
    return CompanyProfile(
        company=name,
        source=source,  # type: ignore[arg-type]
        board_url=board_url,
        open_roles=open_roles,
        analyzed_roles=len(jobs),
        skills=skills,
        similar_roles=[
            CompanyRole(title=job.role, location=job.location, url=job.apply_url)
            for job in jobs[:5]
        ],
    )

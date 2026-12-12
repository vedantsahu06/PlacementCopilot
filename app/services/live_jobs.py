"""Live job search with caching and a labelled fallback to the bundled snapshot.

Flow: JSearch API → ``normalize_posting`` (deterministic skills, inferred family and
seniority) → stored for later scoring by ID → returned as ``JobSummary``.

* Searches are cached (default 24 h) so repeat queries spend no API quota.
* Fetched postings are kept (default 30 days) so ATS/match/skill-gap reports that
  reference them still resolve.
* If the API is not configured, out of quota, or down, results come from the bundled
  96-posting snapshot and ``fallback_reason`` says so. Nothing pretends to be live.
* The API key is sent only as a header and never logged.
"""

import asyncio
import hashlib
import json
import logging
import math
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx
from pymongo import ASCENDING

from app.config import Settings, get_settings
from app.db.mongo import get_db
from app.intelligence.jd.company_boards import normalize_company_name
from app.intelligence.jd.live import (
    LIVE_PREFIX,
    extract_results,
    family_from_title,
    normalize_posting,
)
from app.intelligence.taxonomy import load_taxonomy
from app.schemas.common import RoleFamily, WorkMode
from app.schemas.jd import JobDescription
from app.schemas.jobs import JobSearchRequest, JobSearchResult
from app.schemas.retrieval import JDQuery
from app.services import catalog
from app.services.company_boards import CompanyBoards

logger = logging.getLogger(__name__)


class JobSearchError(RuntimeError):
    """The live provider failed; callers fall back to the snapshot."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# --- provider client -----------------------------------------------------------------


class JSearchClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        search_path: str,
        country: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._path = "/" + search_path.lstrip("/")
        self._country = country
        self._transport = transport

    async def search(self, request: JobSearchRequest, query: str) -> list[dict[str, Any]]:
        params: dict[str, str | int] = {
            "query": query,
            "num_pages": max(1, math.ceil(request.limit / 10)),
            "country": self._country,
            "date_posted": request.date_posted,
        }
        if request.remote_only:
            params["work_from_home"] = "true"
        headers = {
            "X-RapidAPI-Key": self._api_key,
            "X-RapidAPI-Host": urlparse(self._base_url).netloc,
        }
        try:
            async with httpx.AsyncClient(timeout=25, transport=self._transport) as client:
                response = await client.get(
                    self._base_url + self._path, params=params, headers=headers
                )
        except httpx.HTTPError as exc:
            raise JobSearchError(
                f"the job search service could not be reached ({type(exc).__name__})"
            ) from exc
        if response.status_code == 429:
            raise JobSearchError("the job search API quota is used up")
        if response.status_code in (401, 403):
            raise JobSearchError("the job search API key was rejected")
        if response.status_code >= 400:
            raise JobSearchError(f"the job search API returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise JobSearchError("the job search API returned invalid JSON") from exc
        return extract_results(payload)


def dedupe_key(job: JobDescription) -> str:
    """Same opening seen through two sources: company + title + city."""

    city = job.location.split(",")[0]
    return "|".join(
        re.sub(r"[^a-z0-9]+", " ", part.casefold()).strip()
        for part in (normalize_company_name(job.company), job.role, city)
    )


def merge_sources(
    official: list[JobDescription], aggregated: list[JobDescription], limit: int
) -> list[JobDescription]:
    """Official career-page postings first (up to half), then job boards, deduplicated."""

    share = max(3, limit // 2) if aggregated else limit
    ordered = official[:share] + aggregated + official[share:]
    seen: set[str] = set()
    merged: list[JobDescription] = []
    for job in ordered:
        key = dedupe_key(job)
        if key in seen or job.id in {j.id for j in merged}:
            continue
        seen.add(key)
        merged.append(job)
    return merged[:limit]


# --- storage -------------------------------------------------------------------------


class LiveJobStore(Protocol):
    async def initialize(self) -> None: ...

    async def get(self, jd_id: str) -> JobDescription | None: ...

    async def put_many(self, jobs: list[JobDescription], retention: timedelta) -> None: ...

    async def get_query(self, key: str) -> dict[str, Any] | None: ...

    async def put_query(self, key: str, value: dict[str, Any], ttl: timedelta) -> None: ...


class MongoLiveJobStore:
    def __init__(self, database: Any) -> None:
        self.jobs = database["live_jobs"]
        self.queries = database["live_job_queries"]

    @classmethod
    def from_db(cls) -> "MongoLiveJobStore":
        return cls(get_db())

    async def initialize(self) -> None:
        for collection in (self.jobs, self.queries):
            await collection.create_index(
                [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_expires_at"
            )

    async def get(self, jd_id: str) -> JobDescription | None:
        document = await self.jobs.find_one({"_id": jd_id})
        return JobDescription.model_validate(document["job"]) if document else None

    async def put_many(self, jobs: list[JobDescription], retention: timedelta) -> None:
        expires = datetime.now(UTC) + retention
        for job in jobs:
            await self.jobs.replace_one(
                {"_id": job.id},
                {"_id": job.id, "job": job.model_dump(mode="json"), "expires_at": expires},
                upsert=True,
            )

    async def get_query(self, key: str) -> dict[str, Any] | None:
        document = await self.queries.find_one({"_id": key})
        if document is None or _aware(document["expires_at"]) < datetime.now(UTC):
            return None
        return dict(document["value"])

    async def put_query(self, key: str, value: dict[str, Any], ttl: timedelta) -> None:
        await self.queries.replace_one(
            {"_id": key},
            {"_id": key, "value": value, "expires_at": datetime.now(UTC) + ttl},
            upsert=True,
        )


class MemoryLiveJobStore:
    def __init__(self) -> None:
        self.jobs: dict[str, tuple[JobDescription, datetime]] = {}
        self.queries: dict[str, tuple[dict[str, Any], datetime]] = {}

    async def initialize(self) -> None:
        return None

    async def get(self, jd_id: str) -> JobDescription | None:
        entry = self.jobs.get(jd_id)
        return entry[0] if entry and entry[1] > datetime.now(UTC) else None

    async def put_many(self, jobs: list[JobDescription], retention: timedelta) -> None:
        expires = datetime.now(UTC) + retention
        for job in jobs:
            self.jobs[job.id] = (job, expires)

    async def get_query(self, key: str) -> dict[str, Any] | None:
        entry = self.queries.get(key)
        return dict(entry[0]) if entry and entry[1] > datetime.now(UTC) else None

    async def put_query(self, key: str, value: dict[str, Any], ttl: timedelta) -> None:
        self.queries[key] = (value, datetime.now(UTC) + ttl)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# --- service -------------------------------------------------------------------------


def family_profiles(min_share: float = 0.25) -> dict[RoleFamily, set[str]]:
    """Skills required by at least ``min_share`` of a family's curated postings."""

    by_family: dict[RoleFamily, list[JobDescription]] = {}
    for job in catalog.corpus_entries():
        by_family.setdefault(job.role_family, []).append(job)
    profiles: dict[RoleFamily, set[str]] = {}
    for family, jobs in by_family.items():
        counts = Counter(skill for job in jobs for skill in job.requirements.required_skills)
        profiles[family] = {skill for skill, n in counts.items() if n / len(jobs) >= min_share}
    return profiles


class LiveJobService:
    def __init__(
        self,
        settings: Settings,
        store: LiveJobStore,
        client: JSearchClient | None = None,
        boards: CompanyBoards | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        if boards is None and settings.has_company_boards:
            boards = CompanyBoards(settings)
        self.boards = boards
        if client is None and settings.has_live_jobs:
            client = JSearchClient(
                settings.jsearch_api_key or "",
                settings.jsearch_base_url,
                settings.jsearch_search_path,
                settings.jsearch_country,
            )
        self.client = client
        self._profiles: dict[RoleFamily, set[str]] | None = None

    @property
    def live_enabled(self) -> bool:
        return self.client is not None or self.boards is not None

    async def get(self, jd_id: str) -> JobDescription | None:
        job = catalog.get_job(jd_id)
        if job is not None:
            return job
        if jd_id.startswith(LIVE_PREFIX):
            return await self.store.get(jd_id)
        return None

    async def search(self, request: JobSearchRequest) -> JobSearchResult:
        query = request.text.strip()
        if request.location:
            query = f"{query} in {request.location.strip()}"
        if not self.live_enabled:
            return await self._snapshot(request, query, "Live job search is not configured.")

        key = self._cache_key(request, query)
        cached = await self.store.get_query(key)
        if cached is not None:
            jobs = [job for jd_id in cached["ids"] if (job := await self.store.get(jd_id))]
            if jobs:
                return self._result(
                    "live", jobs, query, cached=True, skipped=cached["skipped"],
                    sources=cached.get("sources", {}), note=cached.get("note"),
                )  # fmt: skip

        if self._profiles is None:
            self._profiles = family_profiles()
        board_jobs, board_failed, api_jobs, skipped, api_error = await self._fetch(request, query)

        notes = []
        if api_error and board_jobs:
            notes.append(
                f"Job-board search failed ({api_error}); showing company career pages only."
            )
        if board_failed and len(board_failed) == len(self.boards.directory if self.boards else []):
            notes.append("Company career pages could not be reached.")
        jobs = merge_sources(board_jobs, api_jobs, request.limit)
        if not jobs:
            reason = (
                f"Live search failed: {api_error}."
                if api_error
                else "Live search found no postings with analyzable requirements."
            )
            return await self._snapshot(request, query, reason)

        sources = {
            name: count
            for name, count in (
                ("company_pages", sum(job.source == "company" for job in jobs)),
                ("job_boards", sum(job.source == "live" for job in jobs)),
            )
            if count
        }
        note = " ".join(notes) or None
        retention = timedelta(days=self.settings.live_job_retention_days)
        await self.store.put_many(jobs, retention)
        await self._index(jobs, retention)
        if self.settings.job_search_cache_hours:
            await self.store.put_query(
                key,
                {
                    "ids": [job.id for job in jobs],
                    "skipped": skipped,
                    "sources": sources,
                    "note": note,
                },
                timedelta(hours=self.settings.job_search_cache_hours),
            )
        logger.info(
            "job_search.live ok results=%s sources=%s skipped=%s", len(jobs), sources, skipped
        )
        return self._result("live", jobs, query, skipped=skipped, sources=sources, note=note)

    async def _fetch(
        self, request: JobSearchRequest, query: str
    ) -> tuple[list[JobDescription], list[str], list[JobDescription], int, str | None]:
        """Both sources concurrently; one failing never hides the other."""

        async def from_api() -> tuple[list[JobDescription], int, str | None]:
            if self.client is None:
                return [], 0, None
            try:
                raw = await self.client.search(request, query)
            except JobSearchError as exc:
                logger.warning("job_search.live_failed reason=%s", exc.reason)
                return [], 0, exc.reason
            jobs, skipped = self._normalize(raw, request)
            return jobs, skipped, None

        async def from_boards() -> tuple[list[JobDescription], list[str]]:
            if self.boards is None:
                return [], []
            try:
                return await self.boards.search(request, self._profiles)
            except Exception:
                logger.exception("company_boards.search failed")
                return [], ["all"]

        (api_jobs, skipped, api_error), (board_jobs, failed) = await asyncio.gather(
            from_api(), from_boards()
        )
        return board_jobs, failed, api_jobs, skipped, api_error

    async def search_jobs_for_family(
        self, request: JobSearchRequest
    ) -> tuple[list[JobDescription], JobSearchResult]:
        """Full postings for scoring (skill gap), restricted to the requested family."""

        result = await self.search(request)
        jobs = [job for summary in result.jobs if (job := await self.get(summary.id))]
        if request.role_family is not None:
            jobs = [job for job in jobs if job.role_family == request.role_family]
        return jobs, result

    def _normalize(
        self, raw: list[dict[str, Any]], request: JobSearchRequest
    ) -> tuple[list[JobDescription], int]:
        taxonomy = load_taxonomy()
        if self._profiles is None:
            self._profiles = family_profiles()
        hint = request.role_family or family_from_title(request.text)
        jobs: list[JobDescription] = []
        seen: set[str] = set()
        for item in raw:
            job = normalize_posting(
                item,
                taxonomy,
                family_hint=hint,
                seniority_hint=request.seniority,
                family_profiles=self._profiles,
            )
            if job is None or job.id in seen:
                continue
            seen.add(job.id)
            jobs.append(job)
        return jobs, len(raw) - len(jobs)

    async def _index(self, jobs: list[JobDescription], retention: timedelta) -> None:
        # Imported lazily: retrieval pulls in Chroma, which tests and CLI tools avoid.
        from app.intelligence.jd.retrieval import PUBLIC
        from app.services.retrieval import index_postings

        expires = int((datetime.now(UTC) + retention).timestamp())
        await index_postings(jobs, owner=PUBLIC, expires_ts=expires)

    async def _snapshot(
        self, request: JobSearchRequest, query: str, reason: str
    ) -> JobSearchResult:
        # Imported lazily: retrieval pulls in Chroma, which tests and CLI tools avoid.
        from app.services.retrieval import get_jd_retriever

        # Embedding the query and querying Chroma block; keep them off the event loop.
        retrieved = await asyncio.to_thread(
            get_jd_retriever().retrieve,
            JDQuery(
                text=request.text,
                role_family=request.role_family,
                seniority=request.seniority,
                work_mode=WorkMode.REMOTE if request.remote_only else None,
                top_k=request.limit,
            ),
        )
        jobs = [job for item in retrieved.results if (job := catalog.get_job(item.jd_id))]
        return self._result(
            "corpus",
            jobs,
            query,
            fallback_reason=f"{reason} Showing postings from the saved snapshot instead.",
        )

    @staticmethod
    def _result(
        source: str, jobs: list[JobDescription], query: str, **extra: Any
    ) -> JobSearchResult:
        return JobSearchResult(
            source=source,  # type: ignore[arg-type]
            jobs=[catalog.job_summary(job) for job in jobs],
            query=query,
            **extra,
        )

    def _cache_key(self, request: JobSearchRequest, query: str) -> str:
        material = json.dumps(
            {
                "q": query.casefold(),
                "boards": self.boards is not None,
                "country": self.settings.jsearch_country,
                "date": request.date_posted,
                "remote": request.remote_only,
                "limit": request.limit,
                "family": request.role_family,
                "seniority": request.seniority,
            },
            sort_keys=True,
        )
        return hashlib.sha256(material.encode()).hexdigest()


_service: LiveJobService | None = None


def configure_live_jobs(service: LiveJobService) -> None:
    global _service
    _service = service


def get_live_jobs() -> LiveJobService:
    """The app's service; a memory-backed one when the app has not configured it."""

    global _service
    if _service is None:
        _service = LiveJobService(get_settings(), MemoryLiveJobStore())
    return _service

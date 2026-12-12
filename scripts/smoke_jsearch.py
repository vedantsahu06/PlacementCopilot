"""Check live job search against the real JSearch API (uses 1 request of quota).

    uv run python -m scripts.smoke_jsearch "python backend developer" --location Bengaluru

Prints how many postings came back, how many were usable, and the first few. If the
response envelope or path differs from what the app expects, the result says so.
"""

import argparse
import asyncio
import sys

from app.config import get_settings
from app.schemas.jobs import JobSearchRequest
from app.services.live_jobs import JobSearchError, LiveJobService, MemoryLiveJobStore


async def main(text: str, location: str | None) -> int:
    settings = get_settings()
    if not settings.has_live_jobs:
        print("Live search is off: set JSEARCH_API_KEY and JOB_SEARCH_MODE=live in .env")
        return 1
    service = LiveJobService(settings, MemoryLiveJobStore())
    request = JobSearchRequest(text=text, location=location, limit=10)
    assert service.client is not None
    url = settings.jsearch_base_url + settings.jsearch_search_path
    print(f"GET {url} country={settings.jsearch_country}")
    try:
        raw = await service.client.search(request, f"{text} in {location}" if location else text)
    except JobSearchError as exc:
        print("FAILED:", exc.reason)
        return 1
    print(f"provider returned {len(raw)} postings")
    if not raw:
        print(
            "No postings parsed. If the API answered, its response envelope may differ;"
            " check JSEARCH_SEARCH_PATH and the API docs."
        )
        return 1
    jobs, skipped = service._normalize(raw, request)
    print(f"usable: {len(jobs)}, skipped (no description/skills/link): {skipped}")
    for job in jobs[:5]:
        print(
            f"- {job.role} @ {job.company} | {job.location} | {job.role_family.value}/"
            f"{job.seniority.value} | {len(job.requirements.required_skills)} required skills"
        )
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser()
    parser.add_argument("text", nargs="?", default="python backend developer")
    parser.add_argument("--location", default=None)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.text, args.location)))

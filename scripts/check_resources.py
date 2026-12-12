"""Check every curated learning-resource link and that each skill ID exists.

    uv run python -m scripts.check_resources

Sends one GET per link to the documentation sites; no user data is involved.
"""

import asyncio
import sys

import httpx

from app.intelligence.taxonomy import load_taxonomy
from app.services.learning_resources import load_resources


async def main() -> int:
    resources = load_resources()
    known = load_taxonomy().by_id
    failures = [f"unknown skill id: {skill}" for skill in resources if skill not in known]
    async with httpx.AsyncClient(
        follow_redirects=True, timeout=20, headers={"User-Agent": "resource-link-check"}
    ) as client:

        async def check(skill: str, url: str) -> str | None:
            try:
                response = await client.get(url)
            except httpx.HTTPError as exc:
                return f"{skill}: {url} -> {type(exc).__name__}"
            if response.status_code >= 400:
                return f"{skill}: {url} -> {response.status_code}"
            return None

        results = await asyncio.gather(
            *(check(skill, item.url) for skill, items in resources.items() for item in items)
        )
    failures.extend(result for result in results if result)
    total = sum(len(items) for items in resources.values())
    print(f"checked {total} links for {len(resources)} skills; {len(failures)} problems")
    for failure in failures:
        print("  " + failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

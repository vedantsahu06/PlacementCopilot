"""Validate and ingest the curated JD corpus into MongoDB.

Examples:
    uv run python -m scripts.ingest_jds --dry-run
    uv run python -m scripts.ingest_jds --apply
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.db.repositories.jd_repository import JDRepository
from app.intelligence.jd.corpus import (
    CORPUS_PATH,
    CorpusValidationError,
    load_and_validate_corpus,
)
from app.schemas.jd import CorpusManifest


@dataclass(frozen=True, slots=True)
class IngestionResult:
    dry_run: bool
    manifest: CorpusManifest
    written: int = 0


async def ingest_corpus(
    path: Path | str = CORPUS_PATH,
    *,
    apply: bool = False,
    repository: JDRepository | None = None,
    expected_version: str | None = None,
) -> IngestionResult:
    entries, manifest = load_and_validate_corpus(
        path,
        expected_version=expected_version,
    )
    if not apply:
        return IngestionResult(dry_run=True, manifest=manifest)

    if repository is None:
        if not get_settings().has_mongo:
            raise RuntimeError(
                "MONGODB_URI is not configured; set it in the root .env before using --apply"
            )
        repository = JDRepository.from_db()

    await repository.ensure_indexes()
    result = await repository.upsert_many(entries)
    return IngestionResult(dry_run=False, manifest=manifest, written=result.written)


def _summary(result: IngestionResult) -> dict[str, Any]:
    manifest = result.manifest
    return {
        "status": "validated" if result.dry_run else "ingested",
        "dry_run": result.dry_run,
        "corpus_version": manifest.corpus_version,
        "generated_at": manifest.generated_at.isoformat(),
        "total": manifest.total,
        "by_family": {family.value: count for family, count in manifest.by_family.items()},
        "by_seniority": {
            seniority.value: count for seniority, count in manifest.by_seniority.items()
        },
        "written": result.written,
        "mongo_configured": get_settings().has_mongo,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the validated corpus to MongoDB; omitted means dry-run",
    )
    parser.add_argument("--dry-run", action="store_true", help="explicitly request a dry-run")
    parser.add_argument("--version", default=None, help="require this corpus version")
    args = parser.parse_args(argv)

    if args.apply and args.dry_run:
        parser.error("--apply and --dry-run are mutually exclusive")

    try:
        result = asyncio.run(
            ingest_corpus(
                args.corpus,
                apply=args.apply,
                expected_version=args.version,
            )
        )
    except CorpusValidationError as exc:
        print(json.dumps({"status": "error", "issues": exc.issues}, indent=2))
        return 1
    except RuntimeError as exc:
        print(json.dumps({"status": "error", "issues": [str(exc)]}, indent=2))
        return 1

    print(json.dumps(_summary(result), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

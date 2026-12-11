"""Sync the curated JD corpus into the Chroma collection.

Only new or changed postings are embedded (content-hash comparison); postings that
are no longer in the corpus are deleted.

    uv run python -m scripts.index_jds --dry-run
    uv run python -m scripts.index_jds
"""

import argparse
import json

from app.intelligence.jd.retrieval import sync_index
from app.services import catalog
from app.services.retrieval import get_embedder, get_jd_collection


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="report changes only")
    parser.add_argument("--keep-missing", action="store_true", help="do not delete stale IDs")
    args = parser.parse_args(argv)

    report = sync_index(
        get_jd_collection(),
        catalog.corpus_entries(),
        get_embedder(),
        delete_missing=not args.keep_missing,
        dry_run=args.dry_run,
    )
    print(json.dumps(report.model_dump(mode="json"), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

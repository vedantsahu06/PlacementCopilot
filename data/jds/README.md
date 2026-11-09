# Job Description Corpus

This folder holds the curated market corpus used for deterministic role matching and
retrieval in Phase 1. It is a hand-verified snapshot, not a scraping pipeline.

## Status

Phase 1C complete. The committed snapshot is `corpus-v1.jsonl`.

| Property | Value |
| --- | --- |
| Corpus version | `1.0.0` |
| Entries | 96 |
| Role families | 12, with 8 entries each |
| Seniority | 2 junior, 4 mid, 2 senior per family |
| Source | [Himalayas public jobs API](https://himalayas.app/jobs/api) |
| Collection date | `2026-11-09` |
| Work mode | Remote |
| Verification | Every entry was manually selected and checked |

The 96 postings are real, public Himalayas listings. They were selected to cover all
12 role families and the exact junior/mid/senior mix, not because they are the only
postings available. Postings can expire or be edited after collection.

## Files

- `corpus-v1.jsonl` — one validated `JobDescription` document per line.
- `README.md` — provenance, licensing, schema, and regeneration notes.

The corpus ID is `jd_` followed by the first 16 hex characters of
`sha256(source_url)`. This keeps the ID stable when the snapshot is reloaded.

## Storage format

Each line is a JSON object with:

- `id`, `source_url`, `source_title`
- `company`, `role`, `role_family`, `seniority`
- `location`, `work_mode`, `collected_at`, `corpus_version`
- `raw_text`, `requirements`, `notes`, `verified`

`raw_text` contains a short public excerpt, not the full posting. The excerpt is
limited to 600 characters during generation; the validator rejects excerpts outside
40–800 characters. Derived fields include taxonomy skill IDs, minimum stated years of
experience, and the highest stated education level.

Locations are normalized to a single country, up to three comma-joined countries,
`Worldwide`, or `Multiple countries`.

## Licensing and attribution

- Himalayas is the source of the public postings and URLs.
- Each posting remains the property of the company that published it.
- Only short verbatim excerpts are committed, together with a source URL and
  extracted facts. Full descriptions are not part of the repository.
- The corpus is used for a non-commercial portfolio demonstration. Do not reuse the
  excerpts for commercial redistribution.
- The source URL is the canonical reference. If a posting is removed, keep the
  historical entry or replace it deliberately in a later corpus version.

## Validation

The ingestion CLI validates the complete corpus before any database write:

```powershell
uv run python -m scripts.ingest_jds --dry-run
```

Validation checks:

- exactly 96 entries, 12 families × 8 entries
- exactly 2 junior, 4 mid, and 2 senior per family
- unique IDs, source URLs, and company-role-location combinations
- `verified=true`, non-future `collected_at`, and `https` source URLs
- excerpt length and a single corpus version
- taxonomy skill IDs exist, and required/preferred skills do not overlap
- the generated manifest adds up to the total

The dry run needs no MongoDB connection. Live writes are deferred until Atlas is
configured:

```powershell
uv run python -m scripts.ingest_jds --apply --version 1.0.0
```

`--apply` requires `MONGODB_URI` in the root `.env` or the process environment.

## Regeneration notes

This is a frozen portfolio snapshot. Do not regenerate it on application startup or
on every deploy. To create a later version:

1. Deliberately review replacement postings from the public source.
2. Update the selection list and bump `corpus_version` (for example `1.1.0`).
3. Re-run the generator, then `scripts.ingest_jds --dry-run`.
4. Review the diff before writing to MongoDB and Chroma.

The raw API responses used during curation are kept outside the repository. They are
not required at runtime, and full posting text is never committed.

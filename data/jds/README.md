# Job Description Corpus

This folder will hold the curated corpus used for role insights and retrieval.

## Status

Phase 0 only. The corpus is intentionally empty; ingestion starts in Phase 1.

## Target

- 30–50 job descriptions
- Backend, Frontend, Full-Stack, Data/AI, DevOps/Cloud
- 6–10 roles per family, mixed seniority
- Public or anonymized postings only

## Storage format

Each source file will be JSON with:

```json
{
  "source": "https://example.com/jobs/123",
  "company": "Example Co",
  "role": "Backend Engineer",
  "role_family": "backend",
  "seniority": "mid",
  "location": "Remote",
  "work_mode": "remote",
  "collected_at": "2026-11-06",
  "raw_text": "Short excerpt or anonymized description",
  "notes": "Why this posting is representative"
}
```

Parsed skills, normalized skills, text hashes, and corpus versions are added by the
Phase 1 ingestion script before documents are written to MongoDB and Chroma.

## Licensing rules

- Do not commit full copied job posts unless the source license allows it.
- Prefer short excerpts plus parsed skills and the source URL.
- Anonymized or synthetic descriptions must be labeled as such.
- Record `source`, `collected_at`, and `corpus_version` for every document.

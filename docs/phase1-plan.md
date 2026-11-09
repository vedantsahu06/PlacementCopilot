# Phase 1 Plan — Resume Intelligence, JD Corpus, and Deterministic ATS Scoring

Status: **1A, 1B, 1C, 1D, and 1E complete, awaiting review**. Schemas and taxonomy,
the deterministic PDF/DOCX resume parser, the curated JD corpus and ingestion CLI, the
deterministic ATS/match/insight engines, and the FastAPI + React workspace flow are all
implemented. Phase 2 starts only after review.

## 1. Goal

Turn a user's PDF or DOCX resume into structured data, compare it against a curated
market corpus of real public job descriptions, and produce two separate scores:

- **ATS score** — how well the resume survives resume parsers and ATS filters.
- **Match score** — how well the candidate fits a specific role or job description.

Both scores are deterministic. No LLM contributes to either score. Gemini is only used
later for qualitative prose (explanations, roadmap wording, interview questions, and
resume improvement suggestions).

## 2. Non-goals for Phase 1

- No authentication, payments, or multi-user workspaces.
- No LLM resume parsing.
- No Postgres. MongoDB Atlas is the only persistence layer.
- No scraping pipeline. The corpus is hand-curated and manually verified.
- No niche role families beyond the 12 listed below.
- No roadmap prerequisite violations in accepted output.

## 3. Source-of-truth rules

1. Python/FastAPI owns all business logic and persistence.
2. The old Node backend is reference material only.
3. Root `.env` is authoritative and overrides legacy `backend/.env` and `ai_agent/.env`.
4. MongoDB stores resumes, parsed results, corpus documents, ATS reports, Chroma link
   metadata, LangGraph checkpoints, and long-term memory. No other database.
5. MongoDB access uses raw async PyMongo repositories, not an ODM.
6. Chroma Cloud stores embeddings only. Gemini embeddings are generated explicitly and
   passed to Chroma; Chroma's local ONNX embedder is never used.

## 4. Role families and corpus

Exactly 12 families:

| # | Family | Scope |
|---|--------|-------|
| 1 | `backend` | Server-side APIs and services |
| 2 | `frontend` | Web UI engineering |
| 3 | `fullstack` | End-to-end web product work |
| 4 | `mobile` | iOS/Android/cross-platform |
| 5 | `data_engineering` | Pipelines, warehouses, data platforms |
| 6 | `data_science` | Analytics, experimentation, classical ML |
| 7 | `ai_ml` | ML engineering, LLM/ML systems |
| 8 | `devops_cloud` | DevOps, SRE, platform, cloud |
| 9 | `cybersecurity` | AppSec, security engineering, GRC |
| 10 | `qa_automation` | Test automation and quality engineering |
| 11 | `embedded_iot` | Firmware, embedded, IoT |
| 12 | `it_network` | IT infrastructure, networking, systems |

SRE and platform roles map to `devops_cloud`. DBA and data-infrastructure roles map to
the data families. Blockchain/Web3, game development, AR/VR, mainframe/ERP, UX, and
product roles are out of scope for v1.

### Corpus size and mix

- 12 families x 8 job descriptions = **96 entries**.
- Per family: **2 junior, 4 mid, 2 senior**.
- Every entry is a real public posting with a source URL, company, role title, seniority,
  location, work mode, collection date, and corpus version.
- Store a short excerpt plus extracted requirements, not the full copyrighted posting.
- Manually verify title, company, family, seniority, and source URL.
- User-submitted job descriptions are stored separately and never mutate the market corpus.
- Corpus file: `data/jds/corpus-v1.jsonl`, one JSON object per line.
- Embedding/indexing runs only after MongoDB is reachable.

## 5. Resume parsing pipeline

Resume parsing is layered and deterministic:

1. **File validation** — extension, MIME type, size limit, non-empty payload.
2. **Text extraction** — `pypdf` for PDF, `python-docx` for DOCX.
3. **Quality checks** — scanned PDF, too little text, encoding damage, multi-column hints.
4. **Normalization** — Unicode cleanup, whitespace, bullet glyphs, date formats.
5. **Section detection** — contact, summary, education, experience, projects, skills,
   certifications, achievements.
6. **Entity extraction** — contact fields, education entries, experience entries,
   project entries, dated ranges, bullets.
7. **Skill normalization** — match against the curated taxonomy.
8. **Scoring metadata** — confidence, warnings, and `needs_review`.

PDF and DOCX are both first-class inputs. Internships, training, and freelance work are
counted as Experience for section detection and page-length scoring.

### Confidence and warnings

The parser emits `confidence` in `[0, 1]` and `needs_review: bool`. Warning codes:

- `SCANNED_PDF`
- `LOW_TEXT_QUALITY`
- `MULTI_COLUMN_LAYOUT`
- `MISSING_SECTION:*`
- `UNPARSED_DATE_RANGE`
- `NO_BULLETS`
- `UNKNOWN_SKILLS`

Low-confidence parses enter a manual correction flow. An LLM fallback is deferred until
fixtures demonstrate that the deterministic parser is insufficient.

## 6. Skill taxonomy

- Hand-curated JSON file: `data/taxonomy/skills.json`.
- Target size: 200–250 canonical skills.
- Categories: language, framework, library, database, cloud, devops, data, ai_ml, mobile,
  testing, security, embedded, networking, tool, concept, soft_skill.
- Every skill has a stable slug ID, canonical name, category, aliases, and a
  case-sensitivity flag.
- Matching is deterministic and boundary-aware, not raw substring search.
- Required distinctions:
  - `C` vs `C++` vs `C#`
  - `Java` vs `JavaScript`
  - `React` vs `React Native`
  - `Node.js`, `CI/CD`, `Postgres`, `K8s`
  - case-sensitive `Go` and `R`
- Unknown skill tokens are preserved as warnings, not silently dropped.

## 7. ATS score

Weights are user-supplied and fixed. Component maximums must total exactly 100.

| Component | Weight |
|-----------|--------|
| Parsing/extractability | 20 |
| Section structure | 15 |
| Contact/basic info | 5 |
| Keyword coverage | 30 |
| Keyword relevance/placement | 10 |
| Formatting/length | 10 |
| Bullet quality | 10 |
| **Total** | **100** |

The ATS score is role-specific. Keyword coverage compares the resume against the skills
and requirements of a selected role/JD set. The report includes per-component weighted
scores and human-readable evidence. A schema test enforces the total.

## 8. Match score (Phase 1D)

Deterministic dimensions only:

- Required-skill coverage
- Preferred-skill coverage
- Experience level fit
- Education fit where the JD asks for it
- Project/domain relevance
- Seniority alignment

Fixed match weights: required skills 35, preferred skills 10, experience 20,
education 10, project relevance 15, seniority 10; total 100. The report separates
matched skills, missing skills, strengths, and gaps. Gemini prose is additive and never
changes the numeric score.

## 9. MongoDB collections

| Collection | Purpose |
|------------|---------|
| `resumes` | Raw upload metadata, extracted text, hashes |
| `resume_parses` | Versioned structured parse results |
| `jd_corpus` | Curated market corpus |
| `jd_submissions` | User-provided job descriptions |
| `ats_reports` | Deterministic ATS reports |
| `match_reports` | Deterministic match reports |
| `role_insights` | Cached corpus aggregates |
| checkpoints / store | LangGraph persistence and long-term memory |

## 10. API surface (Phase 1)

- `POST /api/resumes` — upload and parse a PDF or DOCX.
- `GET /api/resumes/{id}` — retrieve parse result and warnings.
- `PATCH /api/resumes/{id}` — apply manual corrections.
- `POST /api/ats/score` — score a resume against a role or JD.
- `GET /api/roles` — list the 12 families and corpus counts.
- `GET /api/roles/{family}/insights` — corpus aggregates.
- `POST /api/match` — deterministic candidate-to-JD match.

## 11. Implementation steps

### 1A — Contracts and taxonomy

- Pydantic schemas for resume, JD, taxonomy, ATS, and match reports.
- Curated `skills.json` with 200–250 skills.
- Taxonomy loader and boundary-aware matcher.
- Fixtures and tests for schemas, taxonomy integrity, and normalization edge cases.
- `pytest` and `ruff` clean.

### 1B — Resume parser

- PDF/DOCX validation and extraction.
- Normalization, section detection, contact/education/experience/project extraction.
- Bullet extraction, confidence, warnings, manual-correction contract.
- Fixture corpus of representative resumes; no live Mongo required for unit tests.

### 1C — JD corpus and ingestion

- Curate 96 real public JDs with the required seniority mix.
- Validate corpus JSON against schemas.
- Repository and ingestion script; MongoDB/Chroma writes remain blocked until Atlas is live.
- Source snapshot: Himalayas public jobs API, collected `2026-11-09`, corpus `1.0.0`.
- Deterministic extraction of excerpts, taxonomy skills, minimum years, and education.
- Full-corpus validator and a dry-run ingestion CLI that requires no MongoDB.
- Raw async PyMongo repository for `jd_corpus`; live `--apply` is deferred until Atlas works.

### 1D — ATS and match engines

- Implement the seven ATS components.
- Implement deterministic match dimensions and role insights.
- Unit tests with fixed expected scores.

### 1E — API and UI integration

- FastAPI routes, repositories, error handling.
- React screens for upload, corrections, ATS report, role insights, and match report.
- End-to-end verification on Render-compatible settings.

## 12. Acceptance criteria for Phase 1

- 96 corpus entries, 12 families, exact 2/4/2 seniority mix.
- PDF and DOCX resumes both parse; low-confidence cases produce actionable warnings.
- ATS weights total exactly 100 and component math is reproducible.
- Match score is deterministic and separate from ATS.
- No LLM in either score path.
- Roadmap prerequisite graph has zero violations.
- All tests and linters pass; no secrets committed.

## 13. Step 1A verification record

Date: 2026-11-09

- 241 curated skills across all 16 categories.
- 71 tests pass (`uv run pytest -q`).
- `ruff check` and `ruff format --check` pass.
- `mypy app` passes with no issues.
- Required ambiguity tests pass: C/C++/C#, Java/JavaScript, React/React Native,
  Node.js, CI/CD, Postgres, K8s, case-sensitive Go/R.
- No MongoDB, Gemini, or Chroma calls are required for 1A.

## 14. Step 1B verification record

Date: 2026-11-09

- PDF extraction via `pypdf`; DOCX extraction via `python-docx`, including paragraphs,
  tables, headers, and footers.
- File validation covers extension, magic bytes, MIME type, size, and corrupt files.
- Deterministic parsing covers contact, summary, education, experience, internships,
  freelance work, training, projects, certifications, achievements, skills, dates,
  bullets, confidence, and warnings.
- Quality warnings implemented: `SCANNED_PDF`, `LOW_TEXT_QUALITY`,
  `MULTI_COLUMN_LAYOUT`, `MISSING_SECTION:*`, `UNPARSED_DATE_RANGE`, `UNPARSED_ENTRY`,
  `NO_BULLETS`, `UNKNOWN_SKILLS`.
- Taxonomy expanded to **249 skills** after parser testing exposed data/AI gaps.
- 124 tests pass (`uv run pytest -q`).
- `ruff check`, `ruff format --check`, and `mypy app` pass.
- No MongoDB, Gemini, or Chroma calls are required for 1B.
- Known limitation: layout-heavy or image-only resumes can require manual correction,
  which is the intended low-confidence flow.

## 15. Step 1C verification record

Date: 2026-11-09

- Corpus: `data/jds/corpus-v1.jsonl`, 96 entries, 12 families × 8 entries.
- Seniority mix: 24 junior, 48 mid, 24 senior; every family has exactly 2/4/2.
- Source: public Himalayas listings, all remote, collected `2026-11-09`, version `1.0.0`.
- Every entry has a unique ID, source URL, and company-role-location combination.
- `raw_text` stores a 148–604 character public excerpt; full posting text is not committed.
- Extracted requirements contain 3–39 taxonomy skill IDs per entry; no entry is empty.
- Extraction fixes verified: “children aged 8–16 years” no longer becomes 16 years, and
  Stripe’s “2–12+ years” range resolves to a minimum of 2 years.
- `uv run python -m scripts.ingest_jds --dry-run` validates all 96 entries and needs no Mongo.
- Repository tests use a fake async collection; no live Atlas write was attempted.
- 150 tests pass (`uv run pytest -q`).
- `ruff check`, `ruff format --check`, and `mypy app` pass.
- Known block: the configured Atlas host is dead, so `--apply`, repository integration,
  Mongo checkpoint/store smoke tests, GridFS, and Chroma indexing remain deferred.

## 16. Step 1D verification record

Date: 2026-11-09

- Seven deterministic ATS components implemented with the fixed 20/15/5/30/10/10/10 weights.
- Six deterministic match dimensions implemented with fixed 35/10/20/10/15/10 weights.
- Match reports include matched and missing skills, strengths, gaps, evidence, and the
  estimated resume experience in years.
- Role insights aggregate the 96-entry corpus per role family: seniority mix, top required
  and preferred skills, education levels, experience buckets, locations, and work modes.
- No LLM participates in ATS, match, or role-insight numbers.
- Fixed-fixture regression tests lock the backend ATS total at **84.65** and the backend
  mid-level match total at **45.73**.
- Every role family is checked to produce complete aggregates whose counts sum to 8.
- 176 tests pass (`uv run pytest -q`).
- `ruff check app scripts tests`, `ruff format --check app scripts tests`, and `mypy app` pass.
- Live MongoDB verification is still blocked by the dead Atlas host and is not required by 1D.

## 17. Step 1E verification record

Date: 2026-11-09

- Workspace API implemented:
  - `POST /api/resumes` validates, parses, stores metadata + extracted text, and returns
    a `ResumeBundle` with parse v1.
  - `GET /api/resumes/{id}` returns the resume and latest parse version.
  - `PATCH /api/resumes/{id}` applies manual corrections as a new parse version.
  - `GET /api/roles` lists the 12 role families with corpus counts.
  - `GET /api/roles/{family}/jobs` lists corpus jobs with an optional seniority filter.
  - `GET /api/roles/{family}/insights` returns deterministic aggregates.
  - `POST /api/ats/score` scores a stored resume against a role/JD set.
  - `POST /api/match` scores a stored resume against one corpus job.
- Storage boundary: `STORAGE_MODE=auto|mongo|memory`. `auto` prefers Mongo and falls back
  to an ephemeral memory store; production `render.yaml` pins `STORAGE_MODE=mongo` so
  startup fails instead of silently losing data.
- Repository persistence: `resumes`, `resume_parses` (versioned), `ats_reports` (IDs
  prefixed `ats_`), and `match_reports` (IDs prefixed `match_`). Raw file bytes are never
  stored.
- Corrections merge contact fields individually, replace supplied lists and skills,
  validate every skill ID against the taxonomy, and mark the parse reviewed.
- Runtime role/job/insight reads come from the committed corpus through
  `app/services/catalog.py`, so the demo does not depend on Mongo ingestion.
- `/api/ready` reports `storage` and `persistent`; the UI exposes the same truth.
- React five-step flow implemented: upload, parse review/corrections, ATS report, role
  insights/jobs, and match report. The current resume ID is restored from
  `localStorage` through a React Query fetch.
- `web/public/sample-resume.pdf` parses as Arjun Mehta with 2 experience entries,
  2 projects, 29 skills, confidence 0.95, and no warnings.
- Browser end-to-end run on `http://127.0.0.1:8000` with memory storage:
  upload -> parse review -> corrections saved as parse v2 -> ATS **72.8** ->
  8 backend jobs -> match **51.7** for a ClanX junior role.
- 194 tests pass (`uv run pytest -q`).
- `ruff check app scripts tests`, `ruff format --check app scripts tests`, and `mypy app` pass.
- `npm run lint` passes with two pre-existing shadcn fast-refresh warnings.
- `npm run build` passes (`tsc -b && vite build`).
- Known block: the configured Atlas host is dead and the root `.env` has no replacement.
  Live Mongo upload/correction/report persistence, `scripts/smoke_mongo.py`,
  `scripts/smoke_checkpoint.py`, `scripts/ingest_jds.py --apply`, GridFS, and Chroma
  indexing remain unverified. The memory fallback keeps the demo usable for review.


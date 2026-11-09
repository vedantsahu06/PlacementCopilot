# Placement Copilot

An AI career intelligence agent for resume analysis, job-description matching, skill-gap
planning, and interview preparation.

> **Status: Phase 1 complete — deterministic resume intelligence and a working product flow.**
> Canonical schemas, a 249-skill curated taxonomy, deterministic PDF/DOCX parsing, a
> 96-entry public JD corpus, deterministic ATS/match/role-insight engines, and a five-step
> React workspace are in place. The API/UI flow runs on MongoDB Atlas in production and on
> an ephemeral memory store for demos. Live Atlas verification is still pending a working
> cluster URI.

## Why this project

Most resume tools produce a keyword score and generic advice. Placement Copilot is designed
to answer a more useful question:

> What should I learn next, why does it matter for the roles I want, and how do I prove it?

The agent combines a curated job-description corpus, deterministic skill analysis, and
Gemini-backed reasoning. A supervisor routes work to specialist flows rather than letting a
free-roaming model decide everything.

## Architecture

```text
React SPA (Vite + TypeScript + Tailwind)
        |
        | HTTPS / SSE
        v
FastAPI
  |-- REST API and run orchestration
  |-- LangGraph supervisor
  |     |-- Resume intelligence
  |     |-- JD / market intelligence
  |     |-- Career planning
  |     `-- Interview preparation
  |
  |-- Gemini             reasoning + generation
  |-- Chroma Cloud       JD vectors / semantic retrieval
  `-- MongoDB Atlas      app data + checkpoints + long-term memory
```

One Render Docker service serves both the API and the built React app. MongoDB is the only
database: domain documents, GridFS files, LangGraph checkpoints, and the long-term store.

## Stack

| Layer | Choice |
|---|---|
| API | Python 3.13, FastAPI, Pydantic v2 |
| Agent | LangGraph 1.x, LangChain |
| LLM | Gemini 3.5 Flash / Flash Lite |
| Retrieval | Chroma Cloud, Gemini embeddings |
| Persistence | MongoDB Atlas, `langgraph-checkpoint-mongodb`, `langgraph-store-mongodb` |
| UI | React 19, Vite, TypeScript, Tailwind CSS 4, shadcn/ui, TanStack Query, Recharts |
| Deploy | Docker, Render |

## Repository layout

```text
app/
  api/routes/          health, resume, role, and scoring endpoints
  db/                  async MongoDB client and repositories
  graph/               shared state and checkpoint spike
  intelligence/        taxonomy, resume parser, JD extraction, scoring engines
  schemas/             canonical Pydantic contracts
  services/            workspace storage, corpus catalog, Gemini, and Chroma
  config.py            environment-backed settings
  main.py              FastAPI app and SPA host
web/                   React five-step product workspace
scripts/               provider smoke tests and JD ingestion
tests/                 API, parser, taxonomy, corpus, scoring, and repository tests
data/taxonomy/         curated skill taxonomy
data/jds/              validated 96-entry job-description corpus
docs/                  phase notes and runbooks
backend/               legacy Node/Express implementation (reference only)
ai_agent/              legacy LangGraph experiment (reference only)
```

## Local setup

Prerequisites: Python 3.13, `uv`, Node 22+, and provider credentials.

```bash
uv sync --python 3.13
cp .env.example .env        # fill in keys; Windows: copy .env.example .env

cd web
npm install
cd ..

uv run uvicorn app.main:app --reload
```

In a second terminal:

```bash
cd web
npm run dev
```

- App: http://localhost:8000 (built SPA) or http://localhost:5173 (Vite dev server)
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health
- Readiness: http://localhost:8000/api/ready?deep=true

`STORAGE_MODE` controls persistence:

- `auto` (default) uses MongoDB when reachable, otherwise an ephemeral memory store.
- `mongo` requires MongoDB and fails startup if it is unavailable (production setting).
- `memory` always uses the ephemeral store for local demos and tests.

The settings loader also accepts the existing `backend/.env` and `ai_agent/.env` files during
local development. Do not commit those files.

## Product flow

1. **Upload** a PDF or DOCX, or use `web/public/sample-resume.pdf`.
2. **Review** the deterministic parse, fix contact fields, summary, skills, or entries, and
   save the corrections as a new parse version.
3. **Run an ATS report** for a role family, optional seniority, or one specific corpus job.
4. **Explore role insights**: skill demand, seniority mix, education, experience, locations,
   work modes, and the underlying corpus jobs.
5. **Run a match report** for a selected job, with matched and missing skills, strengths,
   gaps, and six weighted dimensions.

The current resume ID is restored from `localStorage`, so a page refresh keeps the workspace
without requiring authentication. The header badge reports whether storage is MongoDB or an
ephemeral demo store.

## Verification

```bash
uv run pytest
uv run ruff check app scripts tests
uv run ruff format --check app scripts tests
uv run mypy app
uv run python -m scripts.ingest_jds --dry-run

uv run python -m scripts.smoke_mongo
uv run python -m scripts.smoke_chroma
uv run python -m scripts.smoke_gemini
uv run python -m scripts.smoke_checkpoint

cd web
npm run lint
npm run build
```

Current Phase 1 status: **194 tests pass**, backend lint/format/type checks pass, and the
React lint/build pass. A browser end-to-end run with memory storage completed upload,
review, corrections (parse v2), ATS scoring, role insights, and job matching.

`ingest_jds --dry-run` validates the 96-entry corpus without touching MongoDB. Use
`--apply --version 1.0.0` only after Atlas is configured. The deterministic scoring suite
uses fixed fixtures, so it needs no MongoDB, Gemini, or Chroma access.

`smoke_checkpoint` runs a throwaway graph through a real human-in-the-loop interrupt, resumes
it from a MongoDB checkpoint, and verifies a `MongoDBStore` round-trip.

The live MongoDB checks are currently blocked: the configured Atlas host no longer resolves.
The memory fallback is labeled in the UI and is for demos only. Production uses
`STORAGE_MODE=mongo`, so it cannot silently fall back.

## Deployment

```bash
docker build -t placement-copilot .
docker run --env-file .env -p 8000:8000 placement-copilot
```

`render.yaml` describes the free-tier Render web service. Add secrets in the Render
dashboard; `MONGODB_URI`, `GEMINI_API_KEY`, and Chroma credentials are intentionally not
committed. The container listens on `$PORT` and exposes `/health` for Render's health check.

## Roadmap

| Phase | Scope |
|---|---|
| 0 | Foundation, provider smoke tests, checkpoint spike, deployment skeleton |
| 1 | Canonical schemas, skill taxonomy, 96-entry JD corpus, deterministic parser, ATS/match/insight engines, API and five-step React workspace |
| 2 | Supervisor graph, tool wrappers, Mongo checkpoints, HITL |
| 3 | Long-term memory and three specialist subgraphs |
| 4 | Gemini explanations, skill-gap roadmap, interview preparation, SSE progress |
| 5 | CI, evaluation, Docker/Render polish, portfolio README |

Detailed Phase 0 notes are in [docs/phase0.md](docs/phase0.md). The Phase 1 plan and
verification records are in [docs/phase1-plan.md](docs/phase1-plan.md).

## Legacy code

`backend/` and `ai_agent/` are earlier Node and Python experiments. They remain on the
branch for reference only; the Python service in `app/` is the source of truth. The previous
`v2-langchain` work is preserved in a local git stash.

## Author

Vedant Sahu — backend engineering, AI systems, and career intelligence.

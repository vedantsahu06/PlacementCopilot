# Placement Copilot

An AI career intelligence agent for resume analysis, job-description matching, skill-gap
planning, and interview preparation.

> **Status: Phase 1 — resume intelligence.** Canonical schemas, a 249-skill curated
> taxonomy, deterministic PDF/DOCX resume parsing, and ATS report contracts are in place.
> JD corpus ingestion, scoring engines, and API/UI integration are next.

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
  api/routes/          health and readiness endpoints
  db/                  async MongoDB client
  graph/               shared state and checkpoint spike
  intelligence/        taxonomy matcher and deterministic resume parser
  schemas/             canonical Pydantic contracts
  services/            Gemini and Chroma clients
  config.py            environment-backed settings
  main.py              FastAPI app and SPA host
web/                   React dashboard
scripts/               provider smoke tests
tests/                 API, parser, taxonomy, and schema tests
data/taxonomy/         curated skill taxonomy
data/jds/              curated job-description corpus (Phase 1)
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

The settings loader also accepts the existing `backend/.env` and `ai_agent/.env` files during
local development. Do not commit those files.

## Verification

```bash
uv run pytest
uv run ruff check app scripts tests

uv run python -m scripts.smoke_mongo
uv run python -m scripts.smoke_chroma
uv run python -m scripts.smoke_gemini
uv run python -m scripts.smoke_checkpoint

cd web
npm run lint
npm run build
```

`smoke_checkpoint` runs a throwaway graph through a real human-in-the-loop interrupt, resumes
it from a MongoDB checkpoint, and verifies a `MongoDBStore` round-trip.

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
| 1 | Canonical schemas, skill taxonomy, JD corpus, deterministic core tools |
| 2 | Supervisor graph, tool wrappers, Mongo checkpoints, HITL |
| 3 | Long-term memory and three specialist subgraphs |
| 4 | Full React product flow, SSE progress, reports, role insights |
| 5 | CI, evaluation, Docker/Render polish, portfolio README |

Detailed Phase 0 notes are in [docs/phase0.md](docs/phase0.md).

## Legacy code

`backend/` and `ai_agent/` are earlier Node and Python experiments. They remain on the
branch for reference only; the Python service in `app/` is the source of truth. The previous
`v2-langchain` work is preserved in a local git stash.

## Author

Vedant Sahu — backend engineering, AI systems, and career intelligence.

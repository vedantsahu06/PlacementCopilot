> Historical record. The legacy `ai_agent/`, `backend/` and `app/graph/` code described
> here was removed in the v3 hardening pass; checkpointing now lives in
> `app/copilot/checkpointing.py`.

# Phase 0 — Foundation

Phase 0 exists to prove the new Python stack before product code depends on it.

**Branch:** `v3-python-agent`
**Runtime:** Python 3.13, managed by `uv`
**UI:** React 19 + Vite + TypeScript + Tailwind 4 + shadcn/ui + TanStack Query
**Deploy shape:** one Render Docker service serving FastAPI and the built SPA

## What is in place

### Application

- `app/main.py` — FastAPI factory, CORS, lifespan, `/health`, `/api/health`, `/api/ready`,
  static asset serving, and SPA fallback.
- `app/config.py` — Pydantic settings; can read root `.env`, `backend/.env`, and
  `ai_agent/.env` during local development.
- `app/db/mongo.py` — async MongoDB client, ping, and shutdown helpers.
- `app/services/gemini.py` — Gemini chat-model factory and smoke call.
- `app/services/chroma.py` — Chroma Cloud client and smoke call.
- `app/graph/state.py` — deliberately small shared state for future graphs.
- `app/graph/checkpoint_spike.py` — throwaway interrupt/resume graph.

### Dashboard

The React dashboard at `/` reports live API, MongoDB, Chroma, and Gemini status. It calls
`/api/ready?deep=true`, so the MongoDB card reflects a real ping instead of only checking
whether an environment variable exists. Provider cards poll every 30 seconds.

### Deployment

- Multi-stage `Dockerfile`: build React, then install the Python project into a slim image.
- `render.yaml`: free-tier Docker web service, `/health` check, secrets marked `sync: false`.
- `.env.example`: every setting the service reads.
- `.dockerignore`: no secrets, local venv, Node modules, or legacy apps in the image.

## Verification results

| Check | Result |
|---|---|
| `uv run pytest` | 5 passed |
| FastAPI `/health` and `/api/health` | Passed |
| React `npm run build` | Passed |
| React `npm run lint` | 2 warnings (shadcn constant exports only) |
| Chroma Cloud smoke | Passed; heartbeat returned, `example_jd_collection` listed |
| Gemini smoke | Passed after switching to `gemini-3.5-flash-lite` |
| LangGraph in-memory interrupt/resume | Passed |
| MongoDB Atlas smoke | **Blocked:** configured cluster host no longer resolves |
| Mongo checkpoint + store spike | **Blocked** by the same stale Atlas URI |

The previously configured Atlas host was `cluster.59gux9d.mongodb.net`; DNS returns
NXDOMAIN. That cluster appears to have been deleted. A new Atlas connection string is
required before the Mongo rows can be marked verified.

### Gemini model change

`gemini-2.5-flash-lite` now returns `404 NOT_FOUND` for this API key:

> This model is no longer available to new users. Please update your code to use
> `gemini-3.5-flash-lite`.

Defaults are now:

```text
GEMINI_MODEL=gemini-3.5-flash
GEMINI_LITE_MODEL=gemini-3.5-flash-lite
```

The live smoke test returned `OK`.

## Checkpoint spike

`app/graph/checkpoint_spike.py` builds a three-node graph:

```text
START -> draft -> approval (interrupt) -> finalize -> END
```

The test:

1. Invokes the graph with a `thread_id`.
2. Asserts that `__interrupt__` is present and no final state exists yet.
3. Resumes with `Command(resume={"approved": True})`.
4. Asserts the final state is `done` and at least two checkpoints exist.

`scripts/smoke_checkpoint.py` runs the same graph with `MongoDBSaver` and then verifies a
`MongoDBStore.put/get/delete` round-trip against the same Atlas database. It also sets a
24-hour TTL on checkpoint collections.

## Commands

```bash
uv sync --python 3.13
uv run pytest

uv run python -m scripts.smoke_mongo
uv run python -m scripts.smoke_chroma
uv run python -m scripts.smoke_gemini
uv run python -m scripts.smoke_checkpoint

uv run uvicorn app.main:app --reload

cd web
npm install
npm run dev
npm run build
```

## Readiness semantics

- `/health` is a pure liveness probe with no external I/O. Render uses it.
- `/api/ready` is shallow by default and reports whether each provider is configured.
- `/api/ready?deep=true` pings MongoDB and returns `503` when the ping fails.

Keeping the deep check off the Render health path avoids restart loops during a transient
Atlas or DNS failure.

## Open item

Create a new MongoDB Atlas cluster (free M0), add the current IP to network access, create a
database user, and set `MONGODB_URI` in the root `.env`. The root `.env` is loaded last, so it
overrides the legacy `backend/.env` and `ai_agent/.env` files. Then run:

```bash
uv run python -m scripts.smoke_mongo
uv run python -m scripts.smoke_checkpoint
```

Once both pass, Phase 0 is complete and Phase 1 can start.

## Security follow-ups

- Rotate the Google API key that appears in historical `ai-agent/roadmapGenerator.py` commits.
  Removal in a later commit does not remove it from git history.
- Keep `.env` files out of git; only `.env.example` is tracked.
- For Render's free tier, allow Atlas network access from the deployment environment. Free
  Render services do not have a stable outbound IP, so a broad access list is often necessary.
  Use a dedicated demo database, a strong password, and Atlas alerts.
- Do not expose Gemini or Chroma keys to the browser. All provider calls stay server-side.

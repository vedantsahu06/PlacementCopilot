# Placement Copilot

An AI placement assistant for students and early-career engineers. It reviews resumes,
researches real job postings, finds skill gaps, builds learning roadmaps, and runs mock
interviews, with a LangGraph multi-agent copilot on top.

The design rule throughout: **deterministic code owns facts, the LLM owns language.**
Parsing, scores, skill gaps, IDs, ordering, and durations are computed in Python and
tested. Gemini writes explanations, roadmap content, questions, rewrites, and evaluations,
and its output is validated against those facts before anything is stored.

## What it does

| Capability | How |
|---|---|
| Resume parsing | PDF/DOCX → structured resume with a 249-skill taxonomy (aliases, related skills). Deterministic, no LLM. |
| Career agents (one run) | After upload, five agents run as one LangGraph graph and stream their progress: the resume agent infers role, seniority, location and main language; the job market agent searches live postings and sets aside ones above your level; the ATS agent scores every posting and has Gemini review the top 3; the learning agent computes the skill gap and a roadmap; the interview agent writes questions. The three Gemini steps run in parallel; a failed step is reported without hiding the others. `POST /api/autopilot/runs` (NDJSON stream). |
| Company career pages | 30 companies' official job boards (Greenhouse, Lever, Ashby public JSON, no key), listed in `data/companies/boards.json` and verified on 2026-12-12. Merged into live search, official postings first, deduplicated across sources by company + title + city. |
| Compare a JD | Upload a JD as PDF, DOCX, PNG/JPG/WEBP or text (`POST /api/jobs/upload`, private to the uploader), then get the hybrid ATS for it. Images are transcribed by Gemini; skills are always extracted by the deterministic taxonomy. The fit adds a company profile: skills the company asks for across its other open roles in the same field (from its career page, or job boards for unlisted companies), marked on/missing from the resume. |
| Live job search | Current postings from job boards via JSearch (RapidAPI), cached 24 h. Skills are extracted deterministically; role family and seniority are inferred. Falls back to the saved snapshot, clearly labelled, without a key or when the quota runs out. |
| Hybrid ATS (job fit) | For one posting: rule-based ATS + match scores, plus a Gemini review that reads the real posting (requirements met in other words, missing requirements, advice). Every AI claim is checked against the resume and posting; unsupported ones are dropped. |
| ATS-style score | Weighted rubric (keywords, sections, contact, impact, formatting…) per role family or posting. Deterministic. |
| Job match | One posting vs the resume over six weighted dimensions. Deterministic. |
| Saved snapshot | 96 real postings (12 role families × seniority) embedded with Gemini into Chroma; used for role insights and as the search fallback. |
| Skill gap | Coverage across many postings: matched / adjacent / missing, common vs specific vs preferred-only, priority score. |
| Resume feedback | Gemini review grounded in the ATS score and gap; unsupported claims are dropped. |
| Bullet rewrites | Gemini drafts; a guard rejects any rewrite that adds numbers, skills, or claims not on the resume (`[X%]` placeholders allowed). Applying needs user approval. |
| Roadmap | Budget-aware plan (weeks × hours) computed in code; Gemini fills topics, practice, and mini-projects. Draft → accepted → superseded. |
| Mock interview | Questions grounded in the resume and gaps; answers graded on a fixed rubric (correctness, depth, clarity, examples). |
| Copilot | Supervisor + 4 specialist agents (resume, job market, learning, interview), approval-gated actions, long-term memory. |
| Accounts | Sign-up/sign-in in the web app (scrypt, 30-min JWT + rotating httpOnly refresh cookie), per-user isolation of resumes, reports, artifacts, threads, and memory. |
| Progress | Mark roadmap skills complete; progress against the accepted roadmap. |

## Architecture

```mermaid
flowchart LR
    UI[React SPA] -->|REST + JWT| API[FastAPI]
    API --> AUTH[Auth: scrypt + JWT<br/>refresh rotation · throttling]
    API --> RL[Rate limits<br/>per IP · per user · LLM budget]
    API --> WS[Workspace service<br/>parse · ATS · match]
    API --> CAREER[Career service<br/>gap · roadmap · feedback · rewrites · interview]
    API --> COP[Copilot runtime]
    COP --> SUP[Supervisor agent]
    SUP --> RA[resume_agent]
    SUP --> JA[job_market_agent]
    SUP --> LA[learning_agent]
    SUP --> IA[interview_agent]
    SUP --> ACT[approval-gated actions<br/>apply rewrites · accept roadmap]
    RA & JA & LA & IA --> CAREER
    CAREER --> LLM[Gemini structured output<br/>flash → flash-lite fallback]
    CAREER --> RET[JD retriever<br/>Chroma semantic → lexical fallback]
    WS & CAREER --> DB[(MongoDB<br/>resumes · reports · artifacts · users)]
    COP --> CK[(Mongo checkpoints<br/>TTL 30 days)]
    COP --> MEM[(Mongo store<br/>user memory)]
```

### Copilot turn with an approval

```mermaid
sequenceDiagram
    participant U as User
    participant S as Supervisor
    participant R as resume_agent
    participant T as Tools / services
    U->>S: "Improve my project bullets"
    S->>R: delegate(task)
    R->>T: propose_resume_improvements
    T-->>R: rewrites (guarded), improvement_id
    R-->>S: summary + improvement_id
    S-->>U: proposed rewrites
    U->>S: "Apply them"
    S->>S: apply_resume_improvements → interrupt
    S-->>U: awaiting_approval (interrupt_id, args)
    U->>S: POST /decisions approve | reject
    S->>T: apply (only if approved) → resume parse v2
    S-->>U: result
```

Key decisions:

- **Specialists as tools.** The supervisor calls each specialist as a tool with a
  self-contained task, so a specialist sees only its task, not the whole chat. Artifact IDs
  bubble up into the turn response.
- **Approvals at the supervisor level.** Only two tools change saved data; both are wrapped
  in LangChain's `HumanInTheLoopMiddleware` and resumed with `Command(resume=...)`.
- **Bounded loops.** Model-call and tool-call limits per agent, plus a recursion limit as a
  backstop.
- **Resilience.** Per-minute 429s get short backoff retries; daily quota or server errors
  switch to the fallback model; if every model is out, the API returns a clean `429
  LLM_RATE_LIMITED`.
- **Memory is narrow.** Long-term memory holds structured preferences and progress
  (targets, time budget, accepted roadmap, completed skills, interview summaries), never
  raw chat. Threads (checkpoints) expire after 30 days. Anonymous users get no memory.

## Security

- Secrets come only from the environment; `.env` files are git- and docker-ignored.
- Passwords: `hashlib.scrypt` with per-user salt and constant-time comparison. Login gives
  the same answer for unknown emails and wrong passwords.
- JWT (HS256) with `exp`/`iat`/`iss`/`typ` checks; access tokens last 30 minutes. The
  refresh token is an opaque, hashed, single-use httpOnly cookie (`SameSite=Strict`,
  `Secure` in production) that rotates on every refresh; replaying a used one revokes
  the whole session family. Logout revokes it. The web app keeps the access token in
  memory only.
- Login throttling per email and per IP; registration limit per IP.
- Production refuses to start without a 32+ character `JWT_SECRET`, `AUTH_MODE=required`,
  MongoDB storage, and `DEBUG=false`. It never falls back to in-memory storage.
- Abuse and cost limits: per-IP request rate, per-user (or per-IP for anonymous) hourly
  and daily budgets on every endpoint that calls Gemini, and a request-size cap.
- Isolation: every resume, report, artifact, copilot thread, and memory profile is
  owner-scoped, enforced in the workspace and career services (not just the routes).
  Copilot tools take the user and resume only from server-side context, never from
  model-chosen arguments. "Not yours" and "doesn't exist" return the same 404.
- Concurrency: approvals, interview grading, and roadmap acceptance are compare-and-set
  transitions, so concurrent or repeated requests apply once.
- Uploads: type sniffing, size limit, page/character limits.
- Prompt injection: resume text, postings, and candidate answers are wrapped in labelled
  tags with explicit "data, not instructions" rules. The routing eval includes injection
  cases.
- Fabrication guards: rewrites cannot add numbers or skills; feedback drops unsupported
  claims; tool failures tell the agent not to improvise the result.
- Errors: unknown exceptions return a generic 500 with a request ID; traces stay in server
  logs. Logs never contain request bodies, tokens, or resume text, and every log line
  passes a redaction filter (JWTs, bearer tokens, API keys, connection-string passwords,
  email addresses) as a second line of defence.
- Observability: `LOG_FORMAT=json` adds `event` and `fields` to each line. `/api/metrics`
  exposes request, rate-limit, auth-failure, copilot, specialist, model-error and
  parse-fallback counters with route-template labels only (no user IDs, no raw paths).

## API overview

| Area | Endpoints |
|---|---|
| Auth | `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/refresh`, `POST /api/auth/logout`, `GET /api/auth/me` |
| Resumes | `GET /api/resumes` (your history), `POST /api/resumes`, `GET/PATCH /api/resumes/{id}` |
| Scoring | `POST /api/ats/score`, `POST /api/match`, `GET /api/ats/reports/{id}`, `GET /api/match/reports/{id}` |
| Jobs | `POST /api/jobs/search` (live), `POST /api/jobs/fit` (hybrid ATS), `GET /api/jobs/fit/{id}`, `GET /api/jobs/{jd_id}` |
| Market | `GET /api/roles`, `GET /api/roles/{family}/jobs`, `GET /api/roles/{family}/insights`, `POST /api/jds/search` |
| Career | `POST /api/skill-gaps`, `POST /api/roadmaps`, `POST /api/roadmaps/{id}/status`, `POST /api/feedback`, `POST /api/improvements`, `POST /api/improvements/{id}/decision`, `POST /api/interviews` (by role, or `jd_id` for one posting), `GET /api/interviews` (history), `POST /api/interviews/{id}/answers` (+ GETs) |
| Copilot | `POST /api/copilot/chat`, `POST /api/copilot/threads/{id}/decisions`, `GET /api/copilot/threads/{id}` |
| Progress | `GET /api/progress`, `POST /api/progress/update`, `GET/DELETE /api/memory` |
| System | `GET /health`, `GET /api/ready`, `GET /api/usage` (your AI allowance), `GET /api/metrics` (Prometheus; needs `METRICS_TOKEN` in production) |

Interactive docs: `/docs`.

## Setup

Prerequisites: Python 3.13, [uv](https://docs.astral.sh/uv/), Node 22+, a Gemini API key.
MongoDB is optional locally (`STORAGE_MODE=memory`).

```bash
uv sync
cp .env.example .env            # set GEMINI_API_KEY; JWT_SECRET for anything shared
uv run python -m scripts.index_jds   # embed the 96 saved postings into data/chroma (once)
uv run python -m scripts.smoke_jsearch  # optional: verify live job search (JSEARCH_API_KEY)
uv run uvicorn app.main:app --reload
```

UI dev server: `cd web && npm install && npm run dev` (http://localhost:5173).

### Docker

```bash
docker compose up --build             # API + SPA on :8000, MongoDB, Chroma volume
docker compose run --rm index         # optional: the app also indexes on first start
```

### Render

`render.yaml` deploys one Docker service. Set `GEMINI_API_KEY` and `MONGODB_URI` in the
dashboard; `JWT_SECRET` is generated. The free plan has no persistent disk, so the JD
index is rebuilt at startup when empty (a few embedding calls).

> **Chroma Cloud** stopped accepting writes on 2026-12-07 and shuts down on 2026-12-22.
> The default is now an embedded local Chroma (`CHROMA_MODE=local`).

Important settings (see `.env.example`): `STORAGE_MODE`, `AUTH_MODE` (`required`
forces sign-in and is the only mode production accepts; `optional` allows anonymous use
for local development), the rate limits (`API_REQUESTS_PER_MINUTE`,
`LLM_REQUESTS_PER_HOUR`/`_PER_DAY`, `LOGIN_MAX_FAILURES`, `MAX_REQUEST_BYTES`), `AGENT_LLM`, `COPILOT_MODE`
(`multi`/`single`), `RETRIEVAL_MODE`, `LOG_FORMAT` (`json` in production),
`LANGCHAIN_TRACING_V2` + `LANGCHAIN_API_KEY` for LangSmith traces.

## Testing and evaluation

```bash
uv run pytest                     # offline: memory storage, fake LLMs, scripted agents
uv run ruff check app scripts tests && uv run ruff format --check app scripts tests
uv run mypy app
uv run python -m scripts.bench_parser   # parser benchmark table (synthetic corpus)

# Mongo paths (CAS, refresh-token consume, rate-limit counters) against a DISPOSABLE server:
TEST_MONGODB_URI=mongodb://localhost:27017 uv run pytest tests/test_mongo_integration.py

cd web
npm test          # Vitest: session renewal, single-flight refresh, sign-in form
npm run build && npm run e2e   # Playwright: real backend (memory storage, auth required)
```

CI (`.github/workflows/ci.yml`) runs all of the above on every pull request, with a
`mongo:7` service for the integration tests.

The test suite needs no network. Agents are tested with a scripted tool-calling chat model
(delegation, approvals, rejection, thread isolation, memory, loop limits, fallback, quota
errors).

Live checks (use real quota):

| Script | Checks |
|---|---|
| `scripts.smoke_jsearch` | live job search with your JSearch key (1 request) |
| `scripts.smoke_copilot` | 6-turn multi-agent conversation incl. an approval that is rejected |
| `scripts.smoke_career` | gap → feedback → roadmap → rewrites → interview → evaluation |
| `scripts.eval_retrieval` | hit@1 / P@5 / MRR on 24 labelled queries |
| `scripts.eval_copilot_routing` | first-tool accuracy of the supervisor |

Latest recorded results are in [docs/phases/phase-2-6.md](docs/phases/phase-2-6.md).

## Repository layout

```text
app/
  api/routes/        auth, resumes, scoring, roles, career, jobs, copilot, autopilot, progress, health
  copilot/           supervisor + specialists, tools, runtime (HITL, threads), checkpointing
  intelligence/      taxonomy, parser, JD retrieval, scoring, skill gap, generation
  schemas/           Pydantic contracts
  services/          workspace, career, auth, memory, retrieval, storage, Gemini, Chroma
  observability.py   request IDs and logging
data/                taxonomy, JD corpus, eval sets
scripts/             indexing, smoke tests, evaluations
tests/               offline test suite
web/                 React workspace (Phase 1 flow)
```

## Limitations

- The web app runs every agent right after upload (Career agents screen) and pre-fills
  the live jobs, roadmap and mock interview screens with the results; copilot chat is
  for follow-up questions. Progress tracking is API-only for now.
- JSearch's request/response format was implemented from third-party documentation of
  the API; run `scripts.smoke_jsearch` once with your key to confirm it.
- No learning-resources tool: the app cannot verify URLs, and the brief forbids inventing
  them. Roadmaps give topics, practice tasks, and projects instead of links.
- The Gemini free tier allows about 20 requests per day per model; a full copilot session
  uses most of that. Plan for a paid key in real use.
- The JD corpus is a fixed snapshot of 96 postings, not live job data.
- Recruiter features are out of scope; ownership checks and the artifact repository are
  structured so a recruiter role can be added later.

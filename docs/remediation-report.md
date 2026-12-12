# Remediation report (v3-hardening)

Status as of 2026-12-12. The branch `v3-hardening` holds all changes; none are committed.

Every result below comes from a command that was actually run, unless it is marked UNVERIFIED.

## A. Implementation summary by phase

### Phase 1: Security

- **Cross-user IDOR in the legacy `/api/agent`.** Fixed by removing the route. Ownership is also enforced in the workspace and career services, not only in the routes.
  - Every resume, artifact, report, thread and memory profile is owner-scoped.
  - "Not yours" returns the same 404 as "doesn't exist".
  - Copilot tools take the user and resume from server context only, never from arguments the model chooses.
- **Retired:**
  - `app/graph/` (the old supervisor and router) and `app/schemas/agent.py`;
  - the legacy `ai_agent/` and `backend/` trees;
  - their tests and scripts.
  - The checkpointer moved to `app/copilot/checkpointing.py`.
- **Git history:** left as it is, at your request. The sensitive PDFs are deleted from the working tree but still exist in history.

### Phase 2: Production foundations

**Backend auth**
- Access JWT lasts 30 minutes (`typ=access`, `jti`).
- The refresh token is opaque, stored hashed, and sent as an httpOnly `SameSite=Strict` cookie scoped to `/api/auth`. It rotates on every use.
- Reusing an old refresh token revokes the whole session family.
- Logout revokes the session.
- `X-Requested-With` is required on refresh and logout.
- Login is throttled per email and per IP.

**Frontend auth**
- Sign-up and login screens.
- The access token is kept in memory only.
- Concurrent 401s share a single refresh request.
- When the session expires, the user is signed out with a message.
- Protected app shell with a loading splash.
- The query cache is cleared on sign-out.

**Production guard:** startup refuses to run without:
- `AUTH_MODE=required`;
- a `JWT_SECRET` of 32+ characters;
- Mongo storage;
- `DEBUG=false`.

It never falls back to in-memory storage.

**History and limits**
- New endpoint `GET /api/resumes` lists the user's resume history.
- Rate limits per IP and per user.
- Hourly and daily LLM budgets per user.
- Request-size cap.
- All of these are configurable through env vars.

**Blocking I/O** moved to `asyncio.to_thread`: parsing, JD extraction, retrieval, and the live-jobs snapshot.

**Atomic transitions** use compare-and-set on the artifact `_rev`:
- improvement approval (claim, apply, record);
- interview grading;
- roadmap acceptance (the newest acceptance wins).

### Phase 3: Product completeness

**Parser**
- 12-case benchmark covering DOCX, two-column PDF, tables, header contact, a fresher resume with no experience, multi-page, right-aligned dates, scanned, and corrupt files.
- Fixes for these cases:
  - column reordering;
  - split name/contact lines;
  - bullets that continue across a page break;
  - "Work"/"Employment" headings.
- Optional LLM fallback (`PARSER_LLM_FALLBACK`), off by default:
  - fills gaps only;
  - every value must appear verbatim in the resume text;
  - validated with Pydantic;
  - charged against the LLM budget;
  - marks the result `LLM_ASSISTED` and `needs_review`.

**JD retrieval**
- Uploaded JDs and live JDs are indexed with owner, source and expiry metadata.
- Content-hash deduplication.
- Unchanged postings are never re-embedded; metadata-only relabelling.
- Startup runs an incremental sync.
- Results are scoped to public items plus the user's own.
- Retrieval, skill matching and ATS scoring remain separate steps.

**Copilot**
- Specialists return a structured `SpecialistReport` (status, answer, steps, artifacts, errors).
- Interview grading resolves the question from server state, not from IDs the model supplies.
- Approvals carry a server-built before/after `preview`. It is computed per owner, so another user's preview shows nothing.
- When every Gemini model is down, the user gets a graceful error and the failure is counted in metrics.

**UI**
- Resume history.
- Approval cards showing the full before/after diff.
- Roadmap progress bar with "Mark done" buttons (`/api/progress`).
- Curated, link-checked learning resources: 51 skills, official documentation only.
- Interview history, with reopening past sessions.
- "Prepare an interview for this job" from the Jobs and Compare screens (`jd_id`).
- No recruiter module.

### Phase 4: Quality

**Backend tests:** 362 passed, 4 skipped (Mongo). New coverage includes:
- isolation;
- auth hardening;
- concurrency (with a mutation check);
- non-blocking I/O;
- parse fallback;
- the parser benchmark;
- retrieval scoping;
- observability.

**Frontend tests**
- Vitest: 7 tests, including a mutation check on the single-flight refresh.
- Playwright: 3 E2E tests in real Chromium against the real backend.

**CI:** `.github/workflows/ci.yml` runs:
- ruff (lint and format), mypy, pytest with a `mongo:7` service, and the parser benchmark;
- web lint, Vitest, build, and Playwright.

**Logging**
- A redaction filter on every log line masks JWTs, bearer tokens, Google API keys, connection-string passwords, `password=`/`token=` values, and emails.
- In JSON mode each line also gets `event` and `fields`.
- Request logs record route templates only.
- Unknown `/api/*` paths now return a JSON 404 instead of the SPA's HTML page.

**Metrics:** `/api/metrics` serves Prometheus text with:
- HTTP requests and latency by route template;
- rate-limit refusals, auth failures, LLM admissions;
- copilot turns and approvals, specialist runs, model errors, parse-fallback outcomes.

It is closed in production unless `METRICS_TOKEN` is set.

**Usage:** `/api/usage` shows the user's own hourly and daily AI allowance.

## B. Changed files

**Backend: new**
- `app/api/limits.py`, `app/api/routes/ops.py`
- `app/copilot/errors.py`
- `app/intelligence/generation/parse_assist.py`
- `app/metrics.py`
- `app/services/rate_limit.py`, `app/services/learning_resources.py`
- `data/resources/learning_resources.json`

**Backend: modified**
- Routes: auth, autopilot, career, copilot, jobs, resumes, scoring.
- API layer: `deps`, `errors`.
- `config`, `main`, `observability`.
- Copilot: agents, runtime, tools, checkpointing (moved).
- Repositories: artifact, resume.
- Generation: interview, roadmap.
- `jd/retrieval`.
- Resume parsing: blocks, contact, entities, extraction, sections.
- Schemas: `__init__`, api, career, career_api, common, copilot.
- Services: auth, career, live_jobs, retrieval, storage, workspace.

**Backend: deleted**
- `app/graph/*`, `app/api/routes/agent.py`, `app/schemas/agent.py`
- `ai_agent/*`, `backend/*` (68 tracked deletions in total)

**Tests**
- New:
  - `test_security_isolation`, `test_auth_hardening`, `test_concurrency`, `test_mongo_integration`;
  - `test_nonblocking`, `test_parse_assist`, `test_parser_benchmark`;
  - `tests/parser_bench/`.
- Updated:
  - `conftest`, `agent_helpers`, `file_factories`;
  - `test_auth`, `test_career_service`, `test_checkpointing`, `test_copilot`;
  - `test_jd_retrieval`, `test_jd_upload`, `test_live_jobs`;
  - `test_observability`, `test_schemas`, `test_workspace_repositories`.

**Web**
- New:
  - `src/lib/auth.ts`, `src/auth-gate.tsx`, `src/components/auth-view.tsx`;
  - Vitest specs;
  - `e2e/`, `playwright.config.ts`, `web/.gitignore`.
- Modified:
  - `App.tsx`, `main.tsx`, `lib/api.ts`;
  - the copilot, roadmap, interview, jobs, compare and upload views;
  - `package.json` and its lockfile, `vite.config.ts`, `tsconfig.node.json`.

**Ops and docs**
- `.github/workflows/ci.yml`
- `Dockerfile`, `render.yaml`, `.env.example`, `.gitignore`, `pyproject.toml`, `uv.lock`
- `readme.md`, `docs/phase0.md`
- `scripts/bench_parser.py`, `scripts/check_resources.py`

### Breaking changes

1. `/api/agent` is removed. Use `/api/copilot`.
2. In production, anonymous requests get 401 (`AUTH_MODE=required`).
3. `POST /api/interviews` accepts `jd_id` and `role_family` is now optional. This is additive.
4. Unknown `/api/*` paths return a JSON 404 instead of `index.html`.

## C. Security report

| Issue | Status | Evidence |
|---|---|---|
| Cross-user IDOR (legacy agent) | Fixed: route removed; service-level owner checks | `test_security_isolation.py` (user B gets 404 on A's resumes, reports, threads, previews) |
| Token theft via XSS-readable storage | Fixed: access token kept in memory; refresh cookie is httpOnly | Vitest (no storage writes), Playwright (no JWT in storage) |
| Refresh-token replay | Fixed: rotation plus family revocation | `test_refresh_rotates_and_detects_reuse` |
| CSRF on cookie endpoints | Mitigated: `SameSite=Strict`, path-scoped, `X-Requested-With` required | auth hardening tests |
| Credential stuffing | Mitigated: per-email and per-IP throttling | auth hardening tests |
| LLM cost abuse | Mitigated: per-user hourly and daily budgets, per-IP limit, size cap | rate-limit tests |
| Double-apply races | Fixed: compare-and-set transitions | 8 concurrency tests; 5 fail with CAS disabled |
| Secrets in logs | Mitigated: no bodies or tokens logged; redaction filter | `test_redaction_masks_secrets_in_text_and_json_logs` |
| Metrics leakage | Closed in production without a token; no user IDs or raw paths in labels | `test_metrics_count_requests_and_are_closed_in_production` |
| Sensitive PDFs in git history | **Open, by your decision** | Removed from the tree; still in history |
| Prompt injection | Mitigated (tagged untrusted blocks, grounding checks); not eliminated | routing eval includes injection cases |

## D. Architecture

```
React (Vite) ── in-memory access JWT, httpOnly refresh cookie
   │
FastAPI ─ RequestContext (request ID, metrics, redacted logs)
        ─ RequestLimits (per-IP rate, size cap)
        ─ routes → deps (auth, LLMBudget) → services
                                     │
   workspace / career services (owner checks, CAS transitions)
   ├─ deterministic parser → optional grounded LLM fallback
   ├─ ATS + skill match (rule-based)      ├─ JD retrieval (Chroma, owner/expiry scoped)
   ├─ live jobs (JSearch snapshot)        └─ curated learning resources
   └─ copilot: supervisor → specialists (create_agent, HITL middleware,
               model fallback) ─ MongoDBSaver / MongoDBStore (per-user namespaces)
Storage: MongoDB (prod) │ memory (dev/test only; refused in production)
```

## E. Test results (as run, 2026-12-12)

| Check | Result |
|---|---|
| `uv run pytest -q` | 362 passed, 4 skipped |
| Same suite with no `.env` visible (simulating CI) | 362 passed, 4 skipped |
| `ruff check` / `ruff format --check` | pass / 169 files formatted |
| `mypy app` | no issues in 104 files |
| Parser benchmark | 126/126 fields, 12/12 cases. Before the fixes: 4/11 cases. The corpus is synthetic and was written alongside the fixes. |
| Resource link check | 51/51 links OK (live network) |
| `npm test` (Vitest) | 7 passed |
| `npm run lint` | 0 errors, 2 pre-existing warnings (react-refresh) |
| `npm run build` | pass |
| `npm run e2e` (Playwright, Chromium) | 3 passed: sign-up, upload, history, reload restores the session, sign-out revokes it, sign-in; cross-account isolation; JSON 401/404 |
| Mongo integration (4 tests) | **Not run**: no Docker, and running a local mongod was blocked |

## F. Gaps

| Item | Status |
|---|---|
| IDOR fix and isolation | COMPLETE |
| Auth (backend and frontend) | COMPLETE |
| Rate limits and LLM budgets | COMPLETE (memory paths tested). Mongo counters UNVERIFIED. |
| CAS transitions | COMPLETE (memory). Mongo `update_one` CAS UNVERIFIED (CI will run it). |
| Non-blocking I/O | COMPLETE |
| Parser benchmark | PARTIAL: synthetic corpus only; no real-world resumes; no OCR for scanned PDFs (flagged, not read) |
| LLM parse fallback | PARTIAL: tested with fake models; live Gemini UNVERIFIED |
| JD indexing and dedupe | COMPLETE with the lexical embedder; real Gemini embeddings UNVERIFIED |
| Copilot structured outputs, approval preview, Gemini-down handling | COMPLETE (scripted models); live multi-agent run UNVERIFIED in this phase |
| UI: approval diff, progress, resources, interview history, JD prep | PARTIAL: builds and type-checks; not clicked through in a browser |
| Frontend tests and E2E | PARTIAL: auth, upload and isolation flows only |
| CI workflow | UNVERIFIED: written; never run on GitHub |
| Logging redaction and metrics | COMPLETE (per-process counters; no Prometheus or Grafana set up) |
| Recruiter module | Out of scope (not built) |

## G. Deployment checklist

1. Set the production env vars:
   - `ENVIRONMENT=production`, `DEBUG=false`, `AUTH_MODE=required`;
   - `JWT_SECRET`: 32+ random characters;
   - `MONGODB_URI` and `STORAGE_MODE=mongo`;
   - `GEMINI_API_KEY`;
   - `LOG_FORMAT=json`;
   - `METRICS_TOKEN` if you want to scrape metrics.
2. Set `FORWARDED_ALLOW_IPS` to the proxy's address range, or keep `*` only behind Render's proxy. Per-IP limits depend on it.
3. Rotate every key that has ever been in a local `.env` and shared. The root `.env` holds real keys.
4. Open a PR so CI runs, and confirm the Mongo integration job passes.
5. Run `scripts.smoke_copilot` and `scripts.smoke_career` against staging with real Gemini quota.
6. Click through the approval diff, roadmap progress and interview-from-job flows on staging.
7. Check `/api/ready`, then scrape `/api/metrics` with the token.
8. Decide on the history purge of the two PDFs, if the repo will become public.

## H. Verdict

**Private demo: yes.**

**Public demo: after checklist items 3–6.** The Mongo-backed paths, live Gemini, and the new UI flows have not been verified end to end.

**Not production ready yet.** The open items are:
- an unrun CI workflow;
- unverified Mongo CAS and rate-limit paths;
- no real-resume parser evaluation;
- sensitive PDFs still in git history.

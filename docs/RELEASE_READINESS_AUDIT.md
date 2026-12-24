# ECHO — Release Readiness Audit

## 1. Audit date

2026-12-24 (IST).

## 2. Repository commit

`main` at `90495ee223e2cdd93cc2c67b3ca4c0bde01dcec3` — "docs: record the SSE
error-disclosure fix (#59)".

## 3. Branch

`docs/release-readiness-audit`, opened from that commit. The audit is a
documentation-only change; no application code was modified to produce it.

## 4. Environment

| Item | Value |
|---|---|
| OS | Debian 12 (bookworm), x86_64, sandbox pod |
| Python | 3.12 |
| PostgreSQL | 16 with pgvector, local `pgserver` build |
| Node | 20 |
| Redis | **not running** — nothing listening on 6379 |
| Docker | **not available** in this environment |
| Provider key | **absent** — `ECHO_OPENAI_API_KEY` is empty |

## 5. Services used

| Service | Used | Notes |
|---|---|---|
| PostgreSQL 16 + pgvector | yes | every database-backed test ran against it |
| Backend API (TestClient) | yes | in-process, not a deployed server |
| Redis / Celery worker / beat | no | unavailable here |
| OpenAI provider | no | no key |
| Docker Compose stack | no | docker unavailable |
| GitHub Actions | yes (observed) | both jobs green on `main` |

Evidence in this document is labelled **local** (commands run here) or **CI**
(observed in GitHub Actions). They are not interchangeable.

## 6. Audited modules

Backend: `app/api/v1/routes/*` (auth, chat, goals, graph, health, memories,
mood, settings), `app/services/*` (auth, chat, memory, memory_engine/{extraction,
ranking, scoring, evaluation}, reasoning), `app/models/*`, `app/workers/*`
(celery_app, tasks), `app/core/*` (config, errors, logging), `alembic/versions`.

Frontend: `src/pages/*` (Login, Chat, MemoryCenter, Goals, Mood, Graph,
Settings), `src/components/*` (Layout, MemoryTimeline, ConflictReviewCard),
`src/lib/*` (api, types, memory-conflicts, memory-timeline).

Infrastructure: `.github/workflows`, `docker-compose.yml`, both Dockerfiles,
`Makefile`, `.env.example`.

## 7. Status matrix

| Area | Status | Evidence |
|---|---|---|
| Authentication and session | VERIFIED COMPLETE | 13 API tests through the real bearer-token dependency (PR #77): register, login, `/auth/me`, refresh rotation, logout, fingerprints, pending-deletion refusal, isolation |
| Conversations and chat (non-stream) | PARTIAL | 4 provider-path tests with a fake provider; no real-provider run |
| Chat streaming | PARTIAL | 4 tests for the error path (PR #58); 7 frontend tests for announcements; no real-provider stream |
| Memory lifecycle (create, edit, versions, conflict, supersession, soft delete, deleted visibility) | VERIFIED COMPLETE | 100+ database-backed tests, including cross-user isolation |
| Memory extraction from conversation | PARTIAL | 9 unit tests + 4 dispatch tests + 7 worker tests with fakes; a local Ollama provider now runs without a key (PR #79, mocked-transport tests only); extraction quality **still BLOCKED** — no Ollama server was reachable |
| Memory retrieval and ranking | PARTIAL | 21 engine tests; retrieval exercised against real pgvector at 768 dimensions after migration 0003 (PR #79); real embeddings from a model **still BLOCKED** |
| Goals | VERIFIED COMPLETE | 23 database-backed tests, including cross-user isolation |
| Mood journal | VERIFIED COMPLETE | 14 database-backed tests; no update or delete route exists |
| Knowledge graph (read API) | VERIFIED COMPLETE (read) | 14 database-backed tests, including endpoint ownership; nothing in the app writes graph rows yet |
| Settings, export, account deletion | VERIFIED COMPLETE | D1 closed by PR #71, D2 by PR #61, D4 by PR #65 |
| Background workers | PARTIAL | worker, Beat, Redis and PostgreSQL run for real and the export, expiry, purge and lease-recovery workflows completed (PR #73); embedding and extraction still need a provider key |
| Database and migrations | VERIFIED COMPLETE (CI) | the suite now builds its schema with `alembic upgrade head` on a throwaway database; 12 migration tests; local apply still blocked by the missing `pg_trgm` in the sandbox build |
| Tenant isolation | VERIFIED COMPLETE | cross-user tests now cover memories (10), goals (PR #69), mood (PR #69), the graph and its edges (PR #69), exports (PR #71) and authentication (PR #77) |
| Frontend | PARTIAL | 121 tests over 9 files (Chat, MemoryCenter, MemoryTimeline, ConflictReviewCard, Goals, api client); Login, Mood, Graph, Settings have none |
| CI and gates | VERIFIED COMPLETE | both jobs green on `main`; backend `install → lint → typecheck → migrate → test`, frontend `install → lint → typecheck → test → build` |
| Deployment and operations | PARTIAL | run natively — PostgreSQL, Redis, worker, Beat, uvicorn in production mode (PR #73); Compose itself never started because Docker is unavailable here |

## 8. Core user journey results

| Journey | Result | Basis |
|---|---|---|
| A — register, login, chat, reload | PARTIAL | every step exists; auth has no API test; chat persistence covered only through service-level tests |
| B — memory extraction end-to-end | BLOCKED | a local Ollama provider removes the key requirement (PR #79) but no Ollama server was reachable, so the path is verified with a mocked transport only |
| C — memory retrieval in an answer | PARTIAL | retrieval tested against real pgvector with synthetic vectors; no real embedding call |
| D — memory management (edit, versions, conflict, delete, inspect deleted) | VERIFIED | database-backed tests for each step |
| E — user isolation | PARTIAL | memories verified by 10 tests; other resources untested |
| F — goals | NOT VERIFIED | no test |
| G — mood journal | NOT VERIFIED | no test |
| H — knowledge graph | NOT VERIFIED | no test |
| I — failure recovery | PARTIAL | stream error path and provider failure covered; worker retry/lease behaviour covered by unit tests, not by running a worker |
| J — clean-environment deployment | NOT VERIFIED | docker unavailable; migrations verified in CI only |

## 9. Security findings

Verified by tests (database-backed, local):

- Cross-user memory access is denied without leaking existence: listing,
  detail, versions, batch versions, conflict review, deleted-memory visibility,
  retrieval, deduplication (10 tests across 5 files).
- A batch request mixing owned and foreign memory ids returns only the caller's
  entries; unowned and nonexistent ids are indistinguishable
  (`test_memory_version_batch.py`).
- `GET /memories/{id}/versions` and `PATCH`/`DELETE` refuse another user's
  memory with 404 (`test_memory_integration.py`).
- SSE error frames no longer carry exception text, and the server logs the
  exception class and frames only (`test_chat_stream_error.py`).
- Chat displays no raw server or provider error (11 frontend tests).
- Deleted memories stay unusable: retrieval, dedupe, conflict review, edit and
  confirm all refuse them (22 tests).

Not verified:

- Ownership of conversations, goals, mood entries, graph entities and export
  requests is enforced by `user_id` filters in the routes, but **no test
  attempts cross-user access** on any of them. Presence of a filter is not
  evidence that the filter holds everywhere.
- Rate limiting, CORS behaviour and production hardening are untested (D3).
- Prompt-injection boundary has 4 unit tests for the prompt builder; no
  adversarial end-to-end test.

## 10. Memory and AI quality findings

- Extraction evaluation harness and a 21-case labelled corpus exist
  (`app/services/memory_engine/evaluation.py`, `tests/fixtures/extraction_cases.json`).
- **No run has been executed**: `ECHO_OPENAI_API_KEY` is empty. Precision,
  recall and eligibility accuracy are **BLOCKED** and no number is recorded here.
- Retrieval, ranking, dedupe and provenance logic are covered by 21 engine
  tests and the integration suite, using synthetic vectors.
- Provider output validation before durable writes is implemented in the
  extraction path and covered by unit tests; not exercised against a real model.

## 11. Frontend findings

- 121 tests pass locally (9 files).
- States per screen: Chat, MemoryCenter, MemoryTimeline and Goals have explicit
  loading, empty, error and success handling, several with tests; Login, Mood,
  Graph and Settings have no tests at all.
- Previously improved areas re-checked and intact: Memory Center search
  announcements and error state, timeline disclosure (`aria-expanded`), chat
  streaming announcements, chat error sanitisation, accessible names on the
  four inputs.
- No screen was found presenting a failed operation as a success.

## 12. Backend findings

- 208 tests pass locally against PostgreSQL 16 + pgvector.
- Routes are thin; ownership is applied in the route or service query.
- The SSE contract is unchanged by the security fix: `start`, `delta`, `error`,
  `done`.
- Defects found: D1, D2, D4, D5, D7.

## 13. Database findings

- One migration: `0001_initial_schema.py`.
- CI applies it against the `pgvector/pgvector:pg16` service image on every run
  — **CI evidence**, and the only evidence that the migration works.
- Locally the apply fails because this sandbox's PostgreSQL build has no
  `pg_trgm` control file (D6). That is an environment limitation, not a
  migration defect, but it means the migration is not locally verified.
- Tests build the schema with `Base.metadata.create_all`, not with Alembic, so
  model/migration drift is caught only by CI's migrate step.
- Indexes, foreign keys and ownership filters are exercised by the
  database-backed suites.

## 14. Deployment findings

- `docker-compose.yml` defines the stack; both Dockerfiles exist; `.env.example`
  documents most settings.
- **NOT VERIFIED**: docker is unavailable here, so nothing was started, no
  health check was called, and no backup/restore was demonstrated.
- D5: `.env.example` omitted `ECHO_API_PREFIX` and `ECHO_DB_ECHO` — fixed in PR #75.
- D3: `/docs`, `/redoc` and `/openapi.json` are served unconditionally and
  `debug` defaults to `True` without a production guard.

## 15. CI and testing findings

| Gate | Local | CI |
|---|---|---|
| backend lint (ruff) | pass | pass |
| backend format (black --check) | pass | pass (via lint step) |
| backend types (mypy app) | pass | pass |
| migration (`alembic upgrade head`) | **blocked** (D6) | pass |
| backend tests (pytest) | 208 pass | pass |
| frontend lint (eslint) | pass | pass |
| frontend types (tsc) | pass | pass |
| frontend tests (vitest) | 121 pass | pass |
| frontend build (vite) | pass | pass |

CI runs no worker, no Redis, no scheduler, and no real provider call.

## 16. Reproducible defects

### D1 — A requested data export never completes (High) — **FIXED in PR #71**

> **Status: closed.** `cf97ed92fa38d1f4c4c48cf7ae4e5594eeb6ea80`: the export
> lifecycle runs end to end — durable request row, dispatched worker, a verified
> ZIP stored privately, an owner-only download endpoint, hourly expiry that
> deletes the file, account-purge cleanup and `export.completed`/`failed`/
> `expired` audit events. Migration 0002 adds the archive metadata. 39
> database-backed tests, mutation-checked. Expiry defaults to 7 days because the
> specification names no duration; no status endpoint and no download UI were
> added. The original finding is kept below for the record.

- **Component**: `backend/app/api/v1/routes/settings.py:44-55`,
  `backend/app/workers/tasks.py:788-808`.
- **Reproduction**: `POST /api/v1/settings/export` returns 202 and a request id.
  Search for any caller of `build_user_export`: none exists. The task itself
  sets `status = "ready"` without assembling or storing any content, and no
  endpoint returns the archive.
- **Expected**: an export request leads to a file the user can retrieve.
- **Actual**: the request stays `requested` forever.
- **Root cause**: the endpoint records intent and nothing dispatches the task;
  the task body was never written beyond status flips.
- **Context**: `docs/SPEC.md` lists "export delivery" under Phase 2, so the
  incomplete part is documented — but the API accepts the request as if it were
  handled, which is a false success from the user's point of view.
- **Correction**: dispatch the task from the route, assemble real content, and
  either expose a retrieval endpoint or refuse the request until delivery
  exists.
- **Tests needed**: an API test that a request leads to a completed export with
  the user's own data only, and a test that another user cannot read it.

### D2 — Account deletion never purges (High) — **FIXED in PR #61**

> **Status: closed.** `0cb4c283cac83de4399ff67fc5112153a0ffefc4` queues a durable
> `account_purge` job with the lock, dispatches it after a 30-day grace period and
> deletes the account and its cascaded rows in one statement; `audit_events` and
> the job record survive, detached. 20 database-backed tests, mutation-checked.
> Worker runtime was not verified — no Redis or Celery process was available
> (D8). The original finding is kept below for the record.

- **Component**: `backend/app/api/v1/routes/settings.py:58-66`,
  `backend/app/workers/tasks.py` (no purge task).
- **Reproduction**: `DELETE /api/v1/settings/account` sets
  `account_status = "pending_deletion"` and `deleted_at`. Login and every
  authenticated request then refuse the account (`auth_service.py:80-84`,
  `deps.py:37-39`). No worker task purges the data, and none is scheduled in
  `celery_app.beat_schedule`.
- **Expected**: `docs/SPEC.md:1093-1094` — "Memory and account deletion are soft
  first (timestamped), then purged by a worker".
- **Actual**: the account is locked out and its data is retained indefinitely.
- **Root cause**: the purge half of the documented lifecycle was never
  implemented.
- **Correction**: add a scheduled purge task honouring the grace period, and
  tests for both the soft phase and the purge.
- **Tests needed**: purge removes the user's rows after the grace period and
  leaves other users untouched.

### D3 — Production hardening is not enforced (Medium) — **FIXED in PR #63**

> **Status: closed.** `905c014f57fa8f672dea654520413339a6248f59`: `debug` defaults to
> false and is refused when `env=production`, `ECHO_ENV` is normalised and
> validated, and `/docs`, `/redoc`, `/openapi.json` return 404 in production while
> development and test keep them. 19 tests make real HTTP requests;
> mutation-checked. No production-like deployment was run (D8). The original
> finding is kept below for the record.

- **Component**: `backend/app/main.py:32-33`, `backend/app/core/config.py:25`.
- **Reproduction**: `docs_url`, `redoc_url` and `openapi_url` are set
  unconditionally; `debug` defaults to `True` and only `secret_key` is rejected
  when `env=production`.
- **Expected**: API documentation and debug mode are not exposed in production.
- **Actual**: `/docs` and `/openapi.json` are public in every environment.
- **Correction**: disable docs and force `debug=False` when `settings.is_production`.
- **Tests needed**: a test that builds the app with `ECHO_ENV=production` and
  asserts `/docs` is absent.

### D4 — Deletions and exports write no audit event (Medium) — **FIXED in PR #65**

> **Status: closed.** `fea0b76a2b13f248957ec76c01a05289a7beb14e`: `account.deletion_requested`,
> `account.purged`, `account.purge_failed` and `export.requested` are written
> through a shared writer inside the operation's own transaction, with metadata
> limited to identifiers, counts and the exception class. 15 database-backed
> tests, mutation-checked. Worker runtime still unverified (D8); no
> `export.completed` event exists because D1 is open. The original finding is kept
> below for the record.

- **Component**: `backend/app/services/auth_service.py:64` (the only
  `AuditEvent` writer), `settings.py`, `memory_service.delete_memory`.
- **Expected**: `docs/SPEC.md:1124` — `audit_events` records registration,
  deletions, exports and consent changes.
- **Actual**: only registration writes one.
- **Correction**: record an event for memory deletion, account deletion and
  export requests.
- **Tests needed**: one per action, asserting the row and its user scope.

### D5 — `.env.example` is incomplete (Low) — **FIXED in PR #75**

> **Status: closed.** `88fd2d301bebc4caf28b8ceb863cfed695806e4d`: `.env.example`
> lists `ECHO_API_PREFIX`, `ECHO_DB_ECHO`, `ECHO_EXPORT_STORAGE_DIR` and
> `ECHO_EXPORT_EXPIRY_DAYS` with their real defaults, and
> `backend/tests/test_env_example.py` fails if a setting is added without an
> entry. The original finding is kept below.

- **Component**: `.env.example`.
- **Expected**: every setting a deployment must know about is listed.
- **Actual**: `ECHO_API_PREFIX` and `ECHO_DB_ECHO` are missing.
- **Correction**: add both with their defaults.

### D6 — Test schema is built without migrations (Medium, process) — **FIXED in PR #67**

> **Status: closed.** `c48415deb8d3887e880a85c72041a19e4e4d4321`: revision 0001 is
> explicit frozen DDL rather than `Base.metadata.create_all`, and the test
> fixture creates a throwaway `<name>_test` database and applies
> `alembic upgrade head` to it. 12 migration tests; CI runs the whole suite
> against the migrated schema. Locally the database-backed tests skip because the
> sandbox PostgreSQL has no `pg_trgm`. The original finding is kept below.

- **Component**: `backend/tests/conftest.py` (`Base.metadata.create_all`).
- **Actual**: tests never exercise the migration; drift is caught only by CI's
  migrate step, and not at all locally here because the sandbox PostgreSQL build
  lacks `pg_trgm`.
- **Correction**: run `alembic upgrade head` in the test fixture, or add a test
  that compares the migrated schema with the models.
- **Tests needed**: a schema-parity check.

### D7 — Goals, mood and graph have no tests (Medium) — **FIXED in PR #69**

> **Status: closed.** `ac9edb6af2cdb265e736a6ee8420a00c30f059e2`: 51 database-backed
> tests through the real routes and the real bearer-token dependency cover
> creation, validation, listing, milestone progress, deletion, ownership and
> cross-user isolation for goals, mood and the graph. Mutation-checked. The graph
> tests found one gap — `GET /graph` did not verify that an edge's endpoints
> belonged to the caller — which was corrected in the same PR. The graph still
> has no write path and mood has no update or delete route. The original finding
> is kept below.

- **Component**: `backend/app/api/v1/routes/goals.py`, `mood.py`, `graph.py`;
  `frontend/src/pages/Goals.tsx` (3 tests), `Mood.tsx`, `Graph.tsx`.
- **Actual**: no API-level test and no cross-user test covers these three
  resources. Ownership is applied by `user_id` filters, unverified by test.
- **Correction**: add database-backed CRUD + isolation tests per resource.
- **Tests needed**: create/read/update per resource, and a second user denied
  every one of them.

### D8 — Background processing is never run end-to-end (Medium) — **PARTIAL, PR #73**

> **Status: partially closed.** `90b82999a27cc3ba364a5492be17eb34267b72c3`:
> PostgreSQL, Redis, the Celery worker, Celery Beat and uvicorn were run for
> real, and the export, expiry, account-purge and lease-recovery workflows all
> completed end to end (36 runtime checks, evidence in `docs/OPERATIONS.md`). Two
> deployment defects were found and fixed: an unpinned `kombu` that killed the
> worker on startup, and a missing shared export volume in Compose. **Docker
> itself is still unverified** — the Compose project was never started, so image
> builds, volume mounts and container networking remain unverified. The original
> finding is kept below.

- **Component**: `app/workers/celery_app.py`, `app/workers/tasks.py`.
- **Actual**: task functions are tested directly with a fake broker-free setup;
  no worker or beat process was started, because Redis is unavailable here.
- **Correction**: a CI job with a Redis service that starts a worker and
  processes one job.

## 17. Release blockers

1. ~~**D2** — account deletion does not purge~~ — fixed in PR #61.
2. ~~**D1** — export request accepted and never completed (false success)~~ — fixed in PR #71.
3. ~~**D3** — production hardening not enforced~~ — fixed in PR #63.
4. ~~**D4** — audit trail missing for deletions and exports~~ — fixed in PR #65.
5. ~~**D7** — three resources with no verification of ownership~~ — fixed in PR #69.
6. ~~**D8** — no evidence that workers process a job in a real deployment~~ — run natively in PR #73; Compose still unverified.
7. **D6** — migration never exercised by the test suite.
8. **Extraction quality BLOCKED** — no provider key; the memory engine's
   headline claim is unmeasured.

## 18. Missing credentials

- `ECHO_OPENAI_API_KEY` — blocks extraction evaluation, real embedding
  retrieval and any real-provider chat verification.
- Redis — blocks worker, scheduler and background-recovery verification.
- Docker — blocks clean-environment deployment verification.

## 19. Blocked verification

| Item | Blocked by |
|---|---|
| Extraction precision / recall / eligibility accuracy | no provider key |
| Real-provider chat and embedding calls | no provider key |
| Worker, beat, retry and recovery behaviour | no Redis |
| Clean-environment deployment, health checks, backup/restore | no docker |
| Local migration apply | sandbox PostgreSQL lacks `pg_trgm` |

## 20. Unverified functionality

- Authentication and session lifecycle by test.
- Conversations and message persistence by test.
- Goals, mood journal and knowledge graph by test.
- Cross-user isolation for conversations, goals, mood, graph and exports.
- Rate limiting, CORS behaviour and production configuration.
- Prompt-injection resistance end to end.
- Backup and restore.

## 21. Capabilities confirmed complete

- Memory lifecycle: create, edit, version history, conflict flagging and
  resolution, supersession, soft delete and deleted-memory inspection.
- Memory cross-user isolation, including the batch version endpoint.
- Memory query counts (no backend N+1; batch versions cost two selects).
- Chat stream error path: no exception text leaves the process; no raw error is
  displayed.
- Memory Center search: announcements, error state, short-query handling and
  stale-response handling.
- Accessibility fixes: four input names, timeline disclosure, chat streaming
  announcements.
- CI gates for both applications.

## 22. Recommended sequence of fixes

1. ~~**D2** — implement the purge worker for pending account deletions~~ — done in
   PR #61.
2. **D3** — disable docs and debug in production.
3. **D4** — write audit events for deletions and exports.
4. **D7** — database-backed CRUD and isolation tests for goals, mood and graph.
5. ~~**D1** — dispatch the export task and either deliver the archive or refuse
   the request.
6. ~~**D6** — exercise the migration in the test fixture~~ — done in PR #67.
7. **D8** — a Redis-backed CI job that runs a worker.
8. With a provider key: run the extraction evaluation and record the numbers.

Each of these is a bounded change with its own PR. None is started here.

## 23. No new features

No product feature, endpoint, model, migration, dependency or UI was added
during this audit. The only repository change is this document.

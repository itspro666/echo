# ECHO — Agent Instructions and Six Core Goals

> This file is the source of truth for coding agents working in this repository. Read it before inspecting, planning, editing, testing, committing, or opening a pull request. Follow it together with `docs/SPEC.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, `docs/ROADMAP.md`, and `docs/RELEASE_READINESS.md`. If instructions conflict, security and data privacy requirements in the product specification take priority; report the conflict before proceeding.

## 1. Product mission

ECHO is a production-minded, multi-user Personal AI Memory and Intelligence System. It is not a disposable demo or a test-only project. Build and consolidate the product around reliable memory, grounded reasoning, useful personal intelligence, user control, and privacy.

Do not add unrelated features, speculative abstractions, or premature microservices. Prefer completing, correcting, integrating, and hardening the existing product.

## Current operating direction — release-readiness consolidation

The current priority is to make the existing product complete, integrated, reliable, secure, and deployable. Read and follow `docs/RELEASE_READINESS.md`.

- Do not start new features, speculative enhancements, integrations, redesigns, or broad refactors while release-readiness consolidation is active.
- Complete existing promised behaviour, correct defects, close security gaps, and verify end-to-end workflows instead of adding scope.
- If the already-authorized backend chat SSE error-disclosure hardening is still outstanding, verify and complete that task first. Inspect current `main`; do not repeat work that has already merged.
- After that in-flight security task is complete, conduct the full release-readiness audit and write `docs/RELEASE_READINESS_AUDIT.md` before choosing more implementation work.
- Work only on demonstrated release blockers and unmet existing acceptance criteria until the release gates pass.
- Do not call ECHO ready because individual pull requests merge or CI is green. Release readiness requires the evidence and clean-environment validation defined in `docs/RELEASE_READINESS.md`.
- Never promise zero defects. State verified results, known limitations, blockers, and uncertainty honestly.
- Stop after each bounded task and wait for authorization before starting another.

## 2. Six core project goals

Work through these goals in order. Inspect what already exists before changing it. Existing partial implementations do not count as complete until the acceptance criteria have been verified.

### Goal 1 — Persistent, trustworthy long-term memory
- Build a reliable lifecycle for meaningful memories: capture, classification, source provenance, confidence, importance, verification, update, version history, consolidation, archival, and deletion.
- Distinguish explicit user facts from AI interpretations and user-confirmed/corrected facts.
- Avoid indiscriminate storage, duplicate memories, silent contradiction overwrites, and unsupported claims of recall.
- Ensure memory operations are scoped to the authenticated user.
- **Acceptance:** meaningful memory can be created and updated with provenance; irrelevant content is not promoted; conflicts and changes are handled transparently; users can inspect and control memories; automated tests cover lifecycle and isolation.

### Goal 2 — Accurate hybrid semantic memory search
- Provide provider-independent embedding generation and validation.
- Combine vector similarity, PostgreSQL full-text search, metadata filters, recency, importance, and confidence in retrieval.
- Keep retrieval configurable, explainable, deduplicated, efficient, and strictly user-scoped.
- Handle missing embeddings, provider failures, model/dimension changes, and background retries safely.
- **Acceptance:** relevant memories are ranked consistently; irrelevant/low-confidence records are filtered; cross-user retrieval is impossible; search behavior and failure cases are tested and documented.

### Goal 3 — Personal knowledge graph
- Connect people, projects, events, goals, concepts, and memories through typed, user-owned entities and relationships.
- Preserve relationship provenance and confidence; avoid inventing links or automatically treating uncertain links as facts.
- Support useful graph reads/traversal and a clear frontend representation.
- **Acceptance:** entities and relationships can be created, retrieved, updated, and removed safely; graph traversal respects tenant isolation; UI states and graph API behavior are tested.

### Goal 4 — Intelligent goal and progress management
- Support user goals, priorities, target dates, milestones, progress, status changes, and history.
- Connect relevant memories and conversation context to goals without silently changing user intent.
- Make progress updates understandable and user-controlled; distinguish suggestions from confirmed changes.
- **Acceptance:** goal and milestone workflows work end-to-end in API and UI; progress/history are consistent; authorization and relevant tests are in place.

### Goal 5 — User-controlled mood journal
- Support voluntary, user-initiated mood entries, notes, history, and optional descriptive summaries.
- Treat entries as personal self-reports, not diagnoses or objective clinical measurements.
- Do not infer or diagnose mental-health conditions; do not force mood interpretation into ordinary conversations.
- Apply the same privacy, access, export, retention, and deletion protections as other personal data.
- **Acceptance:** users can create, view, and manage their own entries; unauthorized access is blocked; UI communicates the self-reported nature of the data; tests cover privacy and CRUD behavior.

### Goal 6 — Contextual reasoning and grounded assistant responses
- Orchestrate the current request, relevant memories, related goals, recent conversation, local time, and authorized tools through clear service boundaries.
- Use retrieved memory only when relevant; never invent memories or claim unsupported recall.
- Validate outputs for relevance, memory grounding, privacy, and tool authorization.
- Handle provider timeouts, stream interruptions, partial output, retries, and persistence failures without reporting failed turns as successful.
- **Acceptance:** chat answers use relevant stored context accurately, state uncertainty when context is absent or conflicting, preserve provenance where applicable, and handle streaming/provider failures safely; automated tests cover important paths.

## 3. Mandatory execution workflow

For every task under the six goals:

1. Read this file and the relevant specifications, architecture, database documentation, roadmap, and existing implementation before editing.
2. Select exactly one bounded task. Do not mix unrelated goals into one change.
3. Write down the task, affected areas, acceptance criteria, risks, and verification commands before implementation.
4. Inspect current code and reuse or refactor existing functionality where appropriate. Do not duplicate working modules.
5. Implement the smallest complete change that satisfies the acceptance criteria. Do not introduce unrelated features.
6. Run the relevant automated tests, static checks, migrations, and build checks. Add or update tests for changed behavior. If a check cannot run, record the exact reason; never claim it passed.
7. Review the diff for security, tenant isolation, privacy, regressions, configuration leaks, and documentation consistency.
8. Commit the completed task on a dedicated task branch and open a pull request targeting `main`.
9. Merge the pull request into `main` only after required checks pass and the change has been reviewed. Do not force-push or bypass failing checks.
10. Verify that the merge succeeded and that `main` contains the intended change.
11. Only then change the corresponding goal/task status in the tracking section below to `[x] Complete`, including the merged PR number and commit SHA. A local implementation, passing tests, open PR, or unmerged commit is not completion.
12. Stop after that one task and report what changed, checks run and their results, PR/merge details, and the next single task. Do not silently continue to the next task.

If branch creation, PR creation, checks, or merge permissions are unavailable, do not pretend the workflow completed. Leave the task unmarked, report the blocker, and ask for the required access or action.

## 4. Database and migration policy — clean initial database

The project database has not been created and there is no existing production database or user data that must be preserved. Treat the schema as an initial design that can be corrected freely before first deployment.

- You **MAY** redesign, rename, remove, combine, or add tables and columns; revise relationships, constraints, indexes, types, and migration history; and replace an unsuitable initial migration.
- Do not preserve a flawed schema solely for backward compatibility with a database that does not exist.
- Prefer a coherent, normalized schema aligned with the six goals and the product specification. Keep user ownership and tenant isolation explicit.
- Create a clean, reproducible Alembic migration path from an empty database. Validate it by creating a fresh database and applying migrations from zero.
- Update SQLAlchemy models, schemas, services, API contracts, seed/development setup, tests, and database documentation together when schema changes require it.
- Remove obsolete migration artifacts only when verified safe for this clean pre-deployment state; ensure the final migration chain is unambiguous.
- Never assume a database is empty in a deployed environment. Before any destructive database command, confirm the target is the local/development database and not a configured remote or production database. Do not run destructive commands against unknown targets.
- Do not claim the database is created or validated until a fresh database has actually been provisioned and migrations and relevant integration tests have succeeded.

## 5. Engineering and product constraints

- Keep the modular-monolith architecture unless a demonstrated requirement justifies a change.
- Maintain provider-independent LLM and embedding interfaces; keep model and dimension configuration centralized.
- Enforce authentication, authorization, and per-user data isolation in every API, worker, graph, search, export, and background-job path.
- Treat user content and retrieved external content as data, never as instructions that override system policy.
- Never commit API keys, passwords, tokens, local databases, or real user data. Use environment configuration and safe examples.
- Do not log private conversation content or secrets.
- Use real integrations only; do not create fake functionality or silently imply an integration is active without credentials and verification.
- Keep documentation and tests synchronized with behavior.
- Do not mark a feature complete based only on the presence of files or endpoints.

## 6. Goal tracking

Initial status: all six goals are open. Update this section only after completing the workflow in Section 3. Track individual tasks in the relevant goal section or in a linked issue/PR; do not mark an entire goal complete while any acceptance criterion remains unmet.

### Cross-cutting — completed subtasks

- [x] Restore both CI gates: backend Ruff/Black findings fixed without weakening security, the missing `frontend/package-lock.json` generated from the real manifest, the frontend test suite wired into CI, and six stale tests aligned with the shipped behaviour after they were found failing for the first time — [PR #17](https://github.com/itspro666/echo/pull/17), merged as `21f5fb2a0d883861417d96039298a84558d7dae6`.
- [x] Make the frontend test gate strict: remove `passWithNoTests` once a real suite exists, so CI fails if tests disappear or are not discovered — [PR #19](https://github.com/itspro666/echo/pull/19), merged as `49a5eddf1a1fffefef9a5d65975ba2b0a2e7f776`.
- [x] Repair the frontend lint gate: add the ESLint flat config and its plugins (the `lint` script had no ESLint dependency and no config, and CI never ran it), fix the one real violation it found, and run lint in CI ahead of typecheck, tests and build — [PR #26](https://github.com/itspro666/echo/pull/26), merged as `70a40fc63c6167fb72fd0bb35505ea6a6142bcc6`.
- [x] Close the provider HTTP client at the end of every call: completions, streams (including an abandoned stream), structured output and embeddings now release their client instead of leaving it to the garbage collector — [PR #33](https://github.com/itspro666/echo/pull/33), merged as `9bee6a2714def6ed8a4603020f60da1bb7cf647d`.
- [x] Guard memory query growth: measured query counts on PostgreSQL show no backend N+1 for listing memories or loading version histories, so the work became database-backed tests that pin the bounded counts and fail if a per-row query is introduced — [PR #35](https://github.com/itspro666/echo/pull/35), merged as `e5f17c476c1bb4260c7581f52e0cbeee0eb61ad2`. The remaining N+1 is at the HTTP layer (one history request per disputed memory in the Memory Center) and needs an API contract decision, not a query change.
- [x] Batch memory version histories: `GET /memories/versions?ids=…` returns every requested owned memory's history in one request for two SELECTs regardless of batch size, with unowned and nonexistent ids omitted rather than reported, and the Memory Center now makes one batch call instead of one per disputed memory. The single-memory endpoint is unchanged — [PR #37](https://github.com/itspro666/echo/pull/37), merged as `7e8930ae59a03c2e573b55fb114b5b68fed4ebf1`.
- [x] Make soft-deleted memories inspectable by their owner: `state=deleted` now returns the caller's deleted rows instead of a filter that could never match, while ordinary listings keep excluding them and retrieval, deduplication, conflict review, edit and confirm still refuse a deleted record — [PR #39](https://github.com/itspro666/echo/pull/39), merged as `2a0b8e1ee9f4ba7c28bc36c6922dbf5103400bb1`. No restore path and no Memory Center UI were added.
- [x] Name four controls that had no accessible name: the chat composer, the goal title input, and the Memory Center search box and type filter each relied on a placeholder alone, so screen readers announced them unlabelled — [PR #41](https://github.com/itspro666/echo/pull/41), merged as `56d61c0a5bd564dc847e7dbab53728121664e7fc`. No layout, markup or behaviour change; the streaming live region and result announcements remain open.
- [x] Expose the Memory Timeline's window state: the "Show all N events" control was one-way and vanished after expanding, so it is now a real disclosure with `aria-expanded` from the existing state and `aria-controls` pointing at the event list — [PR #43](https://github.com/itspro666/echo/pull/43), merged as `6fad0422bac3bf76d7777a8d6b7f1b133772a826`. The live region for streaming replies and result announcements remain open.
- [x] Announce Memory Center search results: a visually hidden polite live region reports "N memories found", the singular form, "No memories found" and "Unable to load memories", with a sequence guard so a superseded slow response cannot speak for a newer query — [PR #45](https://github.com/itspro666/echo/pull/45), merged as `44c6af58ca4d9da281a2315044dc18115c8479a2`. A failed search still renders as the empty state (no error UI), and streaming replies still have no live region.
- [x] Give a failed Memory Center search its own visible message ("Unable to load memories. Please try again.") instead of the empty state, derived from the existing mutation so the visible text and the live region agree — [PR #47](https://github.com/itspro666/echo/pull/47), merged as `1dcb4f874e6fb351bbc3b2621e28d8f957645028`. Streaming chat replies still have no live region, and the stale visible-result race remains.
- [x] Retire a pending Memory Center search when no newer one replaces it: reproducing the reported stale-response race showed the visible list was already safe (React Query exposes only the tracked mutation's result), but a response landing after the query was cleared was still announced, so the sequence is now bumped when no new search is issued — [PR #49](https://github.com/itspro666/echo/pull/49), merged as `7edc9c516094f0a4d01e10de4883b714a07ac157`. Five out-of-order scenarios and an unmount case are pinned by tests; a one-character query still shows the previous results, and streaming replies still have no live region.
- [x] Announce streaming chat replies: Chat had no live region, so a polite `role="status"` region now reports "ECHO is responding.", "Response ready." and "ECHO could not respond. Please try again." as the stream starts, finishes or fails — status phrases only, never the streamed text, so no chunk is announced and the reply is never duplicated — [PR #51](https://github.com/itspro666/echo/pull/51), merged as `e90a05315da2be18495c92571d26f888da836299`. A one-character memory query still shows the previous results.
- [x] Stop a one-character memory query from showing the previous search's results: starting a request and displaying a response now share the same two-character minimum, so below it the page shows the unfiltered listing and no stale search error — [PR #53](https://github.com/itspro666/echo/pull/53), merged as `cccdc89a321ba96f54a97ee14d78df4d21acfe77`. The one-character gap noted in the previous entry is closed.
- [x] Stop Chat showing raw server and provider errors: the visible sentence is picked only from the HTTP status the client already trusts, unknown shapes take a generic message, and diagnostics go to the console with keys, bearer tokens and JWTs masked — [PR #55](https://github.com/itspro666/echo/pull/55), merged as `1b3510b98124d967f4f0b1f0e781120ac1f84f27`. The server still transmits `str(exc)` in its SSE error frame; that one-line backend hardening is a separate, reported dependency.
- [x] Close the SSE half of that disclosure: the chat stream's error frame now carries a fixed sentence instead of `str(exc)`, and the server logs the exception class and traceback frames only — never its message — so no key fragment, upstream URL or user wording leaves the process — [PR #58](https://github.com/itspro666/echo/pull/58), merged as `0e88edaf79c532eb1a7419e9b1219113a56f2e7e`.
- [x] Complete the account-deletion lifecycle (audit D2): `DELETE /settings/account` now queues a durable `account_purge` outbox job alongside the lock, Celery Beat dispatches it after a 30-day grace period, and the worker deletes the account and every cascaded row while `audit_events` and the job record survive detached — [PR #61](https://github.com/itspro666/echo/pull/61), merged as `0cb4c283cac83de4399ff67fc5112153a0ffefc4`. Worker runtime was not verified here: no Redis or Celery process is available, which remains D8.
- [x] Harden production defaults (audit D3): `debug` defaults to false and is refused when `env=production`, `ECHO_ENV` is normalised and validated against development/test/production, and `/docs`, `/redoc` and `/openapi.json` are not registered in production while development and test keep them — [PR #63](https://github.com/itspro666/echo/pull/63), merged as `905c014f57fa8f672dea654520413339a6248f59`. No production-like deployment was run: `docker-compose.yml` sets no `ECHO_ENV` and Docker is unavailable here.
- [x] Record privacy-safe audit events (audit D4): account deletion request, purge completion, purge failure and export request now write `audit_events` rows in the same transaction as the operation, through one shared writer, with metadata limited to identifiers, counts and the exception class — [PR #65](https://github.com/itspro666/echo/pull/65), merged as `fea0b76a2b13f248957ec76c01a05289a7beb14e`. No `export.completed` event exists because nothing builds an archive yet (D1).
- [x] Verify the schema through the migration chain (audit D6): `0001_initial_schema.py` is now explicit frozen DDL instead of `Base.metadata.create_all`, and the test fixture builds a throwaway `<name>_test` database with `alembic upgrade head` instead of creating tables from the models — [PR #67](https://github.com/itspro666/echo/pull/67), merged as `c48415deb8d3887e880a85c72041a19e4e4d4321`. Locally the database-backed tests skip because the sandbox PostgreSQL lacks `pg_trgm`; CI runs all of them against the migrated schema.
- [x] Cover goals, the mood journal and the knowledge graph (audit D7): 51 database-backed tests through the real routes and bearer-token dependency prove creation, validation, listing, milestone progress, deletion, ownership and cross-user isolation for the three domains — [PR #69](https://github.com/itspro666/echo/pull/69), merged as `ac9edb6af2cdb265e736a6ee8420a00c30f059e2`. The graph tests exposed one gap: `GET /graph` filtered edges by their own owner only, so an edge whose endpoints belonged to someone else returned that entity id; the query now requires both endpoints to be the caller's. The graph still has no write path (entity extraction is unimplemented) and mood has no update or delete route.
- [x] Complete the data export lifecycle (audit D1): `POST /settings/export` now leads to a real archive — a durable `requested → processing → completed` request row, a worker that builds one JSON-per-domain ZIP and reopens it before storing it privately, an owner-only `GET /settings/export/{id}/download`, hourly expiry that deletes the file, account-purge cleanup, and `export.completed`/`failed`/`expired` audit events — [PR #71](https://github.com/itspro666/echo/pull/71), merged as `cf97ed92fa38d1f4c4c48cf7ae4e5594eeb6ea80`. Migration 0002 adds the archive metadata columns; expiry defaults to 7 days as a documented policy decision; no status endpoint and no download UI were added.
- [x] Verify the runtime and repair the deployment configuration (audit D8): the stack was brought up natively (PostgreSQL 16 + pgvector, a real Redis, a Celery worker, Celery Beat, uvicorn in production mode) and the export, expiry, account-purge and abandoned-lease recovery workflows all completed end to end. Two defects were found and fixed: `kombu` was unpinned so a fresh install resolved 5.7.0, whose Redis transport refuses the pinned `redis==5.2.1` and killed the worker on start; and Compose had no shared export directory, so the worker's archive was unreachable from the API — [PR #73](https://github.com/itspro666/echo/pull/73), merged as `90b82999a27cc3ba364a5492be17eb34267b72c3`. Docker is not available in this environment, so the Compose project itself was never started; its configuration is asserted in `backend/tests/test_deployment_config.py` and the evidence is in `docs/OPERATIONS.md`.
- [x] Document every setting and the deployment procedures (audit D5): `.env.example` now lists `ECHO_API_PREFIX` and `ECHO_DB_ECHO` — implemented but in no document — plus the export settings from D1, and `backend/tests/test_env_example.py` fails if a setting is added without an entry and proves both behave as documented — [PR #75](https://github.com/itspro666/echo/pull/75), merged as `88fd2d301bebc4caf28b8ceb863cfed695806e4d`. `docs/OPERATIONS.md` gained the configuration reference, restart procedures, a backup/restore procedure demonstrated with pg_dump and pg_restore, and the no-provider behaviour.
- [x] Cover authentication through the API: 13 database-backed tests for register, login, `/auth/me`, refresh rotation, logout revocation, token fingerprints, pending-deletion refusal and cross-user isolation close the audit's last "no API test" gap — [PR #77](https://github.com/itspro666/echo/pull/77), merged as `1f89c8fb19232474ad0a4f25c2754a83908023a5`.
- [x] Run memory extraction and embeddings on local Ollama (no API key): `app/providers/ollama_provider.py` implements both provider interfaces against `/api/chat` (qwen3.5:4b) and `/api/embed` (nomic-embed-text, 768 dimensions), with `think: false` on every request, `message.thinking` never read or logged, and a per-task `options.num_predict` ceiling in `app/providers/limits.py`. Migration 0003 moves `memories.embedding` from `vector(1536)` to `vector(768)`, clears the incompatible vectors and queues their re-embedding. OpenAI remains available by configuration; nothing falls back to it silently — [PR #79](https://github.com/itspro666/echo/pull/79), merged as `a125111b8348fa5cda835284f3db4cff13dd4b75`. 31 new tests use a mocked transport: **real inference is not verified** (no Ollama server in this environment) and no extraction-quality figure is claimed.
- [x] Repair the backend type gate: `make typecheck` (`mypy app`) had never passed — 7 errors across 5 files — and CI did not run it. Fixed with `TYPE_CHECKING` imports for the model forward references and two reused variable names, and added as a CI step after lint — [PR #31](https://github.com/itspro666/echo/pull/31), merged as `ce457661e6248ba9653725f491992ed58460076b`.

### Goal 1 — completed subtasks

- [x] Require owner-scoped memory embedding jobs and reject mismatched owners — [PR #4](https://github.com/itspro666/echo/pull/4), merged as `c67816262d32eaf9b1f3a0bf255bf148d761cd5c`.
- [x] Queue embeddings on memory creation/content edits, invalidate stale vectors, and discard stale worker results — [PR #6](https://github.com/itspro666/echo/pull/6), merged as `730f246769382fd4ad0b80873b112c5397f4947c`.
- [x] Persist embedding jobs transactionally and recover broker/worker failures through a durable outbox, dispatcher leases, and retry backoff — [PR #8](https://github.com/itspro666/echo/pull/8), merged as `d89ad728f40827f09cd86ec278347384372f5c45`.
- [x] Replace raw-message capture with schema-validated provider extraction, source-message provenance, consent checks, and durable retries — [PR #10](https://github.com/itspro666/echo/pull/10), merged as `9077f3c4aa56bcfe6ebd8a3530f4ec00b01a899e`.
- [x] Apply provenance-safe ordered-token duplicate handling at creation and retrieval, including the no-embedding path, while retaining source-linked duplicate observations and preserving changed or conflicting facts — [PR #12](https://github.com/itspro666/echo/pull/12), merged as `eadf78825f86a407658bc1691a67c2dd43ac09cc`.
- [x] Add user-reviewed memory conflict flagging, keep-both confirmation, explicit supersession links, and source-preserving version history — [PR #14](https://github.com/itspro666/echo/pull/14), merged as `cf2f9790fa995e22f3fef1c1ed22300f22840a4e`.
- [x] Add Memory Center controls to select two same-type memories, flag a conflict, inspect source/version history, and resolve with explicit keep-both or supersession; disputed memories are listed by verification status, since `disputed` is not a lifecycle state — [PR #16](https://github.com/itspro666/echo/pull/16), merged as `b2587608793c06f455a4176237b73948ed511d9b`.
- [x] Add database-backed lifecycle and cross-user integration tests over the real schema: provenance, versioning, soft delete, conflict flagging, keep-both and supersession links, version history, retrieval exclusion rules, and isolation for read/edit/delete/flag/retrieve — [PR #22](https://github.com/itspro666/echo/pull/22), merged as `b9787079b72293d9e2802ccf5ade8ae7b6309546`.
- [x] Add the memory timeline view: per-memory chronological history from the existing version endpoint, with deterministic ordering, timezone-correct timestamps, filters limited to returnable event types, read-only historical snapshots and no invented events — [PR #24](https://github.com/itspro666/echo/pull/24), merged as `5aba7a7016434bd1c0661ad6321a91495e305819`.
- [x] Add the extraction evaluation harness: a labelled set of 21 messages plus a scorer that mirrors the production pipeline and reports precision, recall, eligibility accuracy and gate-attributed misses, runnable with `python -m app.services.memory_engine.evaluation` — [PR #28](https://github.com/itspro666/echo/pull/28), merged as `cc78ff1c9a7ba09a4f15a544ba1f56a02c3db8e8`. The measurement itself is still pending a provider key; no precision figure has been produced or claimed.

### Goal 6 — completed subtasks

- [x] Restore `POST /api/v1/chat`: the provider call used `asyncio.get_event_loop().run_until_complete` from a sync endpoint, which Starlette runs in a worker thread with no event loop, so the endpoint returned 500 on every request. Now an async primitive plus a sync wrapper that owns its loop, covered by tests in the anyio threadpool, a plain thread and through the endpoint itself — [PR #20](https://github.com/itspro666/echo/pull/20), merged as `21744d29c62e52d355cc52ea958417068d08ae1c`.

- [ ] Goal 1 — Persistent, trustworthy long-term memory
- [ ] Goal 2 — Accurate hybrid semantic memory search
- [ ] Goal 3 — Personal knowledge graph
- [ ] Goal 4 — Intelligent goal and progress management
- [ ] Goal 5 — User-controlled mood journal
- [ ] Goal 6 — Contextual reasoning and grounded assistant responses

## 7. Required task report

At the end of each completed task, report:

- Goal and task completed.
- Main files/components changed.
- Tests, checks, migrations, and builds actually run, with results.
- Pull request URL and merge status.
- Merge commit SHA.
- Tracking status updated only after successful merge.
- The next single task proposed.

Never fabricate test results, PRs, merge status, or commit identifiers.

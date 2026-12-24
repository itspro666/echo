# ECHO Release Readiness and Product Completion

## Purpose

This document defines what must be true before ECHO is described as ready for real, everyday use. Passing CI, merging individual pull requests, or having all six goal headings implemented is not sufficient evidence of product readiness.

The target is a coherent, dependable product whose existing workflows work together end-to-end, whose security and data handling have been verified, and whose installation and operation are reproducible.

No software can honestly be guaranteed to be completely error-free. The release standard is therefore: no known release-blocking defects, all critical acceptance criteria demonstrated with evidence, and remaining limitations explicitly documented and accepted. Never promise zero defects.

## Current operating direction: consolidate, do not expand

The current priority is product completion and release readiness, not feature growth.

- Do not start new features, speculative enhancements, integrations, redesigns, or broad refactors while this directive is active.
- Do not turn every small observation into an independent feature request. First determine whether it is a release blocker, a defect in existing promised behaviour, a documentation gap, or a non-blocking future idea.
- Prefer completing and integrating existing functionality, fixing defects, and proving end-to-end behaviour.
- Keep changes bounded, independently testable, and tied to an explicit release criterion.
- Do not mark any of the six core goals complete merely because code or endpoints exist.
- The already-authorized backend chat SSE error-disclosure hardening should be completed first if it is still outstanding on the current branch. Inspect current code and Git history before acting; do not repeat work that has already merged.
- Once that in-flight security item is verified complete, the next major activity is the full release-readiness audit described below. Do not begin another unrelated maintenance task before that audit.

## Stage 1 — Full release-readiness audit

The audit must inspect the actual current repository, not rely on historical summaries or the presence of files. Read `AGENTS.md`, `docs/SPEC.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, and `docs/ROADMAP.md`, then trace the implementation across frontend, API, services, providers, workers, database, configuration, tests, CI, and deployment.

For every user-visible capability and every critical system boundary, classify its status as one of:

- **Verified complete** — the real workflow was exercised and evidence is recorded.
- **Partial** — some paths work, but required behaviour or integration is missing.
- **Defective** — the implementation exists but fails or behaves incorrectly.
- **Blocked** — verification or completion depends on a missing credential, service, decision, or external resource.
- **Not verified** — there is insufficient evidence. Do not present this as complete.

The audit must cover at least the following areas.

### A. Core user journeys

Verify complete workflows, not isolated endpoints:

- Account registration, login, refresh, logout, password change, session expiry, and authorization.
- Creating conversations, sending messages, streaming responses, loading history, and recovering from provider/network failures.
- Memory extraction from eligible conversations, validation, provenance, persistence, and background processing.
- Manual memory creation, inspection, correction, version history, conflict review, supersession, soft deletion, and deleted-memory visibility.
- Memory retrieval in real chat responses, including relevance, source grounding, empty results, provider failure, and no cross-user leakage.
- Goal creation, editing, milestones, progress changes, history, and relevant memory context.
- Mood journal creation, viewing, editing/deletion if supported, and user control.
- Knowledge graph data visibility and its actual supported workflows.
- Settings, privacy controls, data export, account deletion requests, and their real completion paths.

For each journey, record the entry point, involved frontend/API/service/database/worker components, test or manual reproduction, outcome, and known gaps.

### B. Memory quality and AI correctness

- Verify the production extraction pipeline, not only its evaluation harness.
- Run the labelled extraction evaluation against a real configured provider when credentials are available. Record the exact dataset, provider/model, command, date, metrics, failures, and limitations.
- If provider credentials or real labelled examples are unavailable, mark measurement **Blocked**. Never fabricate precision, recall, or quality scores.
- Inspect retrieval ranking, filters, deduplication, provenance, confidence, stale embeddings, missing embeddings, and model/dimension mismatch handling.
- Test memory-grounded answers for relevant recall, irrelevant-memory exclusion, contradictory facts, absent context, and unsupported claims.
- Confirm that provider output is validated before it can create or modify durable user data.

### C. Security, privacy, and data integrity

- Authentication, authorization, session and token lifecycle, and per-user tenant isolation across every API and background task.
- Cross-user access tests for memories, conversations, goals, mood entries, graph data, exports, and background jobs.
- Prompt-injection boundaries: user content, stored memories, and retrieved external content remain data, not higher-priority instructions.
- Secret handling in API responses, SSE frames, browser-visible errors, logs, traces, and configuration.
- Input validation, output validation, rate limits where required, CORS, secure production configuration, and dependency/security checks.
- Transaction boundaries, idempotency, duplicate jobs, retries, worker leases, and partial-failure recovery.
- Deletion, retention, export, and account lifecycle semantics. Confirm what is actually deleted, what is retained, and what is merely marked for later processing.
- Database constraints and ownership filters are verified by tests against the real PostgreSQL/pgvector schema.

Record concrete evidence. A code search alone is not proof that a security property holds.

### D. Frontend and accessibility

Inspect every existing screen and its real states:

- Initial/loading, success, empty, validation, permission-denied, network-failure, server-failure, and recovery states.
- Navigation, refresh, browser back/forward, session expiry, and direct route access.
- Keyboard-only operation, accessible names, focus management, live announcements, semantic structure, and responsive layouts.
- No stale data presented as belonging to a different query, user, conversation, or operation.
- No raw internal/provider errors or secrets displayed to users.

Use automated accessibility checks where available and perform targeted manual keyboard/screen-reader checks for critical flows. Do not claim full accessibility from lint or component tests alone.

### E. Backend, database, and background processing

- API contracts match the actual frontend usage and documented specification.
- Database migrations apply cleanly from an empty database.
- Schema, ORM models, constraints, indexes, and documentation agree.
- Background workers and schedulers start correctly and process jobs end-to-end.
- Retries, poison jobs, worker restarts, broker/database outages, and idempotent recovery are tested.
- Provider timeouts, rate limits, malformed responses, stream interruption, and resource cleanup are tested.
- Query efficiency is measured for important list/detail workflows; avoid both N+1 patterns and unnecessary complexity.

### F. Deployment and operations

- A clean setup can be created from documented instructions without relying on a developer's existing local state.
- Required services, environment variables, provider credentials, migrations, workers, and health checks are documented and validated.
- Production startup rejects unsafe development defaults and missing mandatory configuration.
- Logs are useful, structured, correlated, and free of secrets or private user content.
- Backup and restore are demonstrated, not merely described.
- Database migration and application startup/restart behaviour are verified.
- Health/readiness checks detect unavailable critical dependencies accurately.
- Operational instructions explain how to diagnose, recover, and safely update the application.

### G. Test and CI confidence

- Unit tests validate pure business rules.
- API tests exercise the real application boundary.
- Integration tests use real PostgreSQL/pgvector and relevant worker/broker services where required.
- End-to-end tests cover critical user journeys across frontend and backend.
- Security tests cover tenant isolation, authorization, unsafe output, and secret exposure.
- Failure-path tests cover provider, network, database, queue, and persistence failures.
- CI runs the checks that are actually required for release: formatting, lint, type checking, migrations, backend tests, frontend tests, build, and relevant integration/security suites.
- Tests must fail when the protected behaviour is broken. Do not weaken, skip, or delete tests to obtain a green build.

## Stage 1 deliverable — audit report

Produce `docs/RELEASE_READINESS_AUDIT.md` after inspecting the real codebase. The report must include:

1. Audit date and exact repository commit SHA.
2. Environment and services used; distinguish local, CI, and external-provider evidence.
3. A status matrix for every area above using the five defined statuses.
4. Critical user journeys and their end-to-end results.
5. Release blockers ranked by severity, with exact files/components and reproducible evidence.
6. Missing credentials, infrastructure, product decisions, or manual verification that block conclusions.
7. Tests and commands run, including failures and skipped checks with reasons.
8. A list of existing capabilities that are genuinely complete.
9. A list of partial, defective, blocked, and unverified capabilities.
10. A recommended sequence of bounded release-blocking fixes.
11. Explicit confirmation that no new features were added during the audit.

Do not create a speculative implementation backlog. Every proposed task must map to a demonstrated defect, unmet specification/goal acceptance criterion, security requirement, or release gate.

## Stage 2 — Complete and integrate existing product behaviour

After the audit, work only on the release blockers and unmet existing acceptance criteria.

- Prioritize security, data loss/corruption, tenant isolation, failed core journeys, and deployment blockers.
- Fix root causes rather than adding superficial UI patches.
- Integrate frontend, API, services, database, providers, and workers as one complete workflow.
- Keep the modular-monolith architecture unless evidence demonstrates a real need to change it.
- Do not add optional features or expand product scope.
- Use one bounded change per branch/PR, with deterministic regression tests and required CI.
- Re-run affected end-to-end journeys after fixes, not only the test closest to the changed function.
- Update documentation based on verified behaviour.
- Keep goal statuses open until every acceptance criterion is demonstrated.

If a proposed improvement is not required for safe and correct use of an already-promised capability, record it as a future idea and do not implement it during this phase.

## Stage 3 — Release validation

After all identified release blockers are closed, perform a release-candidate validation from a clean environment.

Required evidence:

1. Fresh database creation and all migrations from zero.
2. Clean application setup using documented instructions.
3. Successful startup of API, frontend, database, broker, worker, and scheduler as applicable.
4. Real provider integration verified with configured credentials; no mock-only claims.
5. Critical end-to-end user journeys pass.
6. Security and tenant-isolation suite passes.
7. Failure and recovery scenarios pass.
8. Frontend production build and backend checks pass.
9. Backup and restore procedure is demonstrated.
10. Health/readiness and operational diagnostics behave correctly.
11. No known release-blocking defects remain.
12. Remaining non-blocking limitations are documented and explicitly distinguished from verified functionality.

The final release report must state **Ready**, **Not ready**, or **Ready with explicitly accepted limitations**, and explain the evidence behind that decision. Only the owner can accept product limitations or approve release. A green CI badge alone never constitutes release approval.

## Release gate checklist

A release cannot be marked ready while any of these is true:

- A critical user journey is broken or not verified.
- User data can be accessed across accounts.
- Secrets or private content leak through responses, logs, or browser-visible diagnostics.
- Core memory extraction or retrieval has not been verified with the real configured integration.
- Durable writes, background processing, or recovery can silently lose or corrupt user data.
- Fresh installation or migrations from an empty database fail.
- A required service or production configuration is undocumented or unverified.
- A critical failure state leaves the user with false success or misleading data.
- Required release checks are skipped, failing, or weakened.
- The audit cannot distinguish verified behaviour from assumptions.

## Working rules

- Be truthful about evidence. Never invent test results, provider measurements, deployment success, or readiness.
- A merged PR means that change was merged; it does not prove the product is ready.
- A passing unit test does not prove an end-to-end workflow.
- A mocked provider does not prove a real provider integration.
- A running local development server does not prove a clean deployment.
- Report blockers directly; do not hide them to keep the status green.
- Do not promise a completely error-free product. Demonstrate that known critical risks and release blockers have been addressed.
- After each bounded task, stop and wait for authorization before starting another.

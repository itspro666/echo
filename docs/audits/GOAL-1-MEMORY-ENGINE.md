# Goal 1 — Memory Engine Baseline Audit

**Date:** 2026-12-23  
**Branch:** `docs/goal1-memory-engine-audit`  
**Scope:** Baseline audit of the memory lifecycle, extraction, retrieval, background tasks, and relevant tests. Subsequent implementation changes are recorded under their merged PRs below.

## Executive summary

ECHO already has a useful memory foundation: user-scoped CRUD and retrieval, confidence/importance scoring, source-message references, version records, soft deletion, and access logs. However, the implementation does not yet satisfy Goal 1's acceptance criteria. Several advertised lifecycle capabilities are partial or disconnected, and there are correctness issues that should be fixed before treating the memory engine as reliable.

This is an audit, not a claim that Goal 1 is complete.

## Findings

### Resolved in PR #4 — Owner-scoped embedding worker lookup

**Original evidence:** `backend/app/workers/tasks.py`, `embed_memory`; `backend/app/services/memory_service.py`, `get_memory`.

The worker calls `get_memory(session, user_id=None, ...)`, but `get_memory` always filters by both `Memory.id` and `Memory.user_id`. A memory row has a non-null user ID, so this lookup cannot match a normal memory. The worker catches the resulting exception and retries it.

**Original impact:** If this task is invoked, embedding work will fail rather than process the memory. The task currently accepts only a memory ID, so the correct ownership context is not carried into the lookup.

**Resolution in PR #4:** Embedding jobs now carry both the memory ID and owner ID. The worker validates both and uses the existing user-scoped lookup; mismatched owners are rejected. The service lookup remains owner-scoped.

### Resolved in PR #10 — Provider-assisted memory extraction

**Original evidence:** `backend/app/workers/tasks.py`, `extract_memories`; `backend/app/services/chat_service.py`, `complete_turn`; `backend/app/services/memory_engine/extraction.py`.

The original placeholder returned `awaiting_provider` or `queued` without extracting memories. The chat completion path used the local regex classifier and stored the raw user message as memory content.

**Implemented in PR #10:** Chat now records an owner-scoped `memory_extraction` outbox job in the same transaction as the assistant reply. A separate Celery Beat dispatcher publishes extraction work to the memory queue and uses the existing outbox lease/retry behavior. The worker calls the configured provider's structured-output interface, and the OpenAI adapter now includes the requested schema in its request.

The result is independently validated before persistence: exact response fields, supported memory type, bounded importance/confidence, tag limits, at most five records, and a case-sensitive evidence substring that must appear in the original user message. The extraction prompt treats the source as untrusted data and rejects instruction-following and unsupported inference. The worker re-checks the authenticated owner, conversation, source message, and memory consent both before and after the provider call. Source-message and consent rows are locked during the final write. Extracted memories retain `source_message_id` and `source_conversation_id`; the memory rows, version rows, embedding outbox jobs, and extraction-job completion are committed together.

**Remaining limitations:** The deterministic classifier remains a narrow eligibility gate, so messages outside its first-person patterns can still be missed. Extraction precision has not yet been measured against a labelled dataset. PR #12 adds exact ordered-token deduplication across messages; semantic paraphrase consolidation, temporal supersession, and contradiction-aware updates remain open.

**Verification:** Added structured-output validation, provider request, prompt-safety, provenance, tenant-isolation, consent, source-edit, dispatch, and atomic-write tests. The latest CI run failed in repository-wide Ruff (99 findings) and the frontend `setup-node` step could not resolve `frontend/package-lock.json`; the filtered Ruff output contained no findings in the files changed by PR #10. Migration and pytest steps were skipped, and tests were not run locally. No automated test or migration pass is claimed.
### Partially resolved in PR #14 — User-reviewed conflict and supersession workflow

**Evidence:** `backend/app/services/memory_service.py`,
`backend/app/api/v1/routes/memories.py`, `backend/app/models/memory.py`,
and `backend/app/workers/tasks.py`.

The scheduled `consolidate_memories` task only archives expired records; its
docstring now accurately describes retention archival rather than claiming to
merge duplicates.

**Implemented in PR #14:** An authenticated user can select two same-type,
same-owner memories and flag the pair as disputed. Both records remain intact,
receive source-bearing version events linked to the other memory, and are
excluded from retrieval until reviewed. The user can explicitly keep both as
confirmed or supersede the related record with the memory selected as current.
The old record retains its content and source provenance, and stores an explicit
`superseded_by_memory_id` link. Generic patch/confirm paths cannot bypass this
workflow. An owner-scoped version-history endpoint exposes the review events.

**Remaining limitation:** The backend does not automatically detect or suggest
contradictions or semantic paraphrases, and the frontend does not yet expose
the review controls. Users must identify the pair themselves and invoke the
authenticated review endpoints.

**Recommended next step:** Add the Memory Center review experience, including
pair selection, source/version inspection, and explicit keep-both or
supersession confirmation. Do not silently merge or delete conflicting facts.

### Resolved in PR #6 — Memory edits invalidate stale embeddings

**Original evidence:** `backend/app/services/memory_service.py`, `update_memory` and `_apply_update`.

When a user changes memory content, the service updates the text and writes a version row, but it does not invalidate or regenerate the existing embedding. The vector can therefore describe the previous content while lexical search uses the new content.

**Original impact:** Hybrid retrieval can rank a changed memory based on semantically stale vector data.

**Resolution in PR #6:** Content edits clear the stale embedding and enqueue a user-scoped job through the durable lifecycle. Workers verify that source content is unchanged before saving a vector, so an old result cannot overwrite a newer edit.

### Resolved in PR #12 — Creation and retrieval use provenance-safe duplicate handling

**Evidence:** `backend/app/services/memory_engine/ranking.py`, `deduplicate`; `backend/app/services/memory_service.py`, `retrieve`.

Before PR #12, creation-time duplicate lookup depended on an available embedding, while retrieval merged semantic and lexical results by primary key and did not invoke deduplication.

**Resolution in PR #12:** Creation always runs a user-scoped lexical candidate lookup, including when no embedding is available. Vector results may broaden the candidate shortlist but cannot override the shared duplicate test. Creation and retrieval use the same rule: same memory type and identical ordered words after lowercasing and punctuation normalization. Word order, numbers, acronyms, prepositions, and other words are retained.

When a duplicate is observed with source provenance, the canonical memory text remains unchanged and a `MemoryVersion` observation stores its own `source_message_id` and `source_conversation_id`. Duplicate observations are idempotent per source. Retrieval suppresses exact duplicates from returned context only; it does not delete stored rows. Semantic paraphrases, changed facts, and contradictions remain separate pending a reviewed consolidation and supersession policy.

### P2 — Memory taxonomy validation is not enforced in the persistence service

**Evidence:** `backend/app/models/memory.py`, `MEMORY_TYPES`; `backend/app/services/memory_service.py`, `create_memory`.

The model documents that allowed memory types are validated in the service layer, but `create_memory` accepts the supplied string without checking it. The API schema may constrain some entry points, but internal callers can bypass that boundary.

**Impact:** Invalid memory types can enter storage and break consistent filtering or presentation.

**Recommended correction:** Validate types at the domain/service boundary and test all creation paths. Keep the taxonomy extensible without requiring a database enum migration.

### P2 — Lifecycle and tenant-isolation test coverage is too narrow

**Evidence:** `backend/tests/test_memory_engine.py`; `backend/tests/test_security.py`.

The suite now includes focused creation/retrieval deduplication, provenance-observation, extraction-worker, and embedding-outbox regression tests. However, it still lacks a comprehensive database-backed lifecycle suite covering create/update/version/delete transactions and negative cross-user cases; the security test file continues to focus mainly on password and token behavior.

**Impact:** The most important memory lifecycle and tenant isolation guarantees are not currently protected by regression tests.

**Recommended correction:** Add database-backed service/API tests for each lifecycle operation and negative cross-user cases; add Celery task tests for ownership, retries, and missing records.

## Recommended implementation order

1. Implement reviewed consolidation and contradiction handling with explicit supersession states, source-preserving history, and confirmation for ambiguous updates. Never silently overwrite or delete conflicting memories.
2. Measure provider-assisted extraction precision and recall against a labelled conversation set before broadening automatic promotion.
3. Add database-backed lifecycle and cross-user integration tests for create, duplicate observation, update, confirm, archive, delete, and retrieval.

## Verification performed

- Inspected the current `main` versions of the memory model, schemas, service, extraction and ranking modules, chat service, memory API routes, Celery tasks/configuration, and memory-related tests.
- Cross-checked the findings against `AGENTS.md`, `docs/SPEC.md`, `docs/DATABASE.md`, and `docs/ROADMAP.md`.
- The original audit was read-only; subsequent code changes are recorded by PR number in the status list below.
- No automated tests or application build were run as part of the original read-only audit.

## Status

- [x] Goal 1 baseline code audit and defect inventory documented.
- [x] Require owner-scoped memory embedding jobs and reject mismatched owners — [PR #4](https://github.com/itspro666/echo/pull/4), merged as `c67816262d32eaf9b1f3a0bf255bf148d761cd5c`.
- [x] Queue embeddings on memory creation/content edits, invalidate stale vectors, and discard stale worker results — [PR #6](https://github.com/itspro666/echo/pull/6), merged as `730f246769382fd4ad0b80873b112c5397f4947c`.
- [x] Persist embedding jobs transactionally and recover broker/worker failures through a durable outbox, dispatcher leases, and retry backoff — [PR #8](https://github.com/itspro666/echo/pull/8), merged as `d89ad728f40827f09cd86ec278347384372f5c45`.
- [x] Replace raw-message capture with schema-validated provider extraction, source-message provenance, consent checks, and durable retries — [PR #10](https://github.com/itspro666/echo/pull/10), merged as `9077f3c4aa56bcfe6ebd8a3530f4ec00b01a899e`.
- [x] Apply provenance-safe ordered-token duplicate handling at creation and retrieval, including no-embedding creation, while preserving source-linked observations — [PR #12](https://github.com/itspro666/echo/pull/12), merged as `eadf78825f86a407658bc1691a67c2dd43ac09cc`.
- [x] Add user-reviewed conflict flagging, keep-both confirmation, explicit supersession links, and source-preserving version history — [PR #14](https://github.com/itspro666/echo/pull/14), merged as `cf2f9790fa995e22f3fef1c1ed22300f22840a4e`.

**Validation note:** PR #14 CI run `51259640766` reported 78 repository-wide Ruff findings, with no findings in files changed by PR #14. The frontend `setup-node` step could not resolve `frontend/package-lock.json`. The lint gate skipped migration and pytest. A local test run was unavailable because this environment could not resolve `github.com`; no automated test or migration pass is claimed.
- [ ] Goal 1 product acceptance criteria remain open.

# Roadmap and current status

> **Release direction:** This roadmap is an implementation inventory, not proof that ECHO is ready for everyday use. The active priority is consolidation and release validation, not new feature work. Follow [Release Readiness](RELEASE_READINESS.md) and do not describe a capability as complete without end-to-end evidence. The full audit must record verified, partial, defective, blocked, and unverified areas before further implementation is selected.


## What is implemented in this repository

- [x] Database schema for every module, with constraints, indexes and a migration
- [x] Authentication: register, login, refresh rotation, logout, password change
- [x] Chat: conversations, message history, non-streaming and SSE streaming endpoints
- [x] Memory engine: deterministic eligibility, provider-assisted structured
      extraction with source evidence/provenance, hybrid retrieval, ranking,
      provenance-safe ordered-token deduplication, user-reviewed conflict
      flagging and keep-both/supersession resolution, source-linked review
      history, versioning, soft delete, access logging and durable
      embedding/extraction outboxes
- [x] Reasoning layer: prompt assembly with memories, goals and history
- [x] Provider abstraction with an OpenAI implementation, retries, timeouts and
      usage accounting
- [x] Goals with milestones and progress
- [x] Mood journal (self-reported only)
- [x] Knowledge graph read API
- [x] Settings, memory switches, export request, account deletion request
- [x] Celery worker with queues, beat schedule and task tracking
- [x] Frontend shell: login, chat with streaming, Memory Center, goals, mood,
      graph, settings
- [x] Backend regression tests and CI workflows for backend and frontend
- [x] Memory timeline view over the stored version history, including conflict and
      supersession events, read-only historical snapshots and event filters

## What is deliberately not finished

| Gap | Why it is open | What it needs |
|---|---|---|
| Extraction precision measurement | The harness and a 21-message labelled set are implemented ([PR #28](https://github.com/itspro666/echo/pull/28)), but no run has been executed: there is no provider key in the development environment, and a score without a real run would be fabricated | Run `python -m app.services.memory_engine.evaluation` with `ECHO_OPENAI_API_KEY`, then review failures and set thresholds; grow the set from real conversations afterwards |
| Assisted conflict suggestions | User-selected conflict pairs, explicit keep-both or supersede decisions, source-preserving version events, supersession links and the Memory Center review UI are implemented; ECHO deliberately does not infer conflicts on its own | Only pursue after extraction precision is measured; suggestions must stay advisory and user-confirmed |
| Tool framework | Specified in section 10, not implemented | Tool registry, schemas, confirmation UI |
| Billing | Schema exists | A payment provider and webhooks |
| RLS | Documented, off by default | Set `echo.user_id` on every transaction, then enable |
| Email delivery | Tokens are stored, no sender | An SMTP or transactional email provider |

## Next three things, in order

1. Run the extraction evaluation against the real provider, review the failures
   it reports, and set precision/recall thresholds from the result. The harness
   is ready; the number is not, and it needs `ECHO_OPENAI_API_KEY`.
2. Decide whether the API should expose soft-deleted memories: `list_memories`
   excludes `deleted_at` rows unconditionally, so `state="deleted"` can never
   match, and the UI has no way to show what was removed.
3. Decide whether to expose per-access history: `memory_access_logs` is written by
   retrieval and user-scoped, but no endpoint returns it, so the timeline can only
   show `last_accessed_at` rather than a history of surfacing events.

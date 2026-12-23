# Roadmap and current status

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
| Extraction precision evaluation | The provider pipeline is implemented, but its precision has not been measured against labelled conversations | Curated labelled conversation set, precision/recall review, and thresholds before broader automatic use |
| Assisted conflict suggestions | User-selected conflict pairs, explicit keep-both or supersede decisions, source-preserving version events, supersession links and the Memory Center review UI are implemented; ECHO deliberately does not infer conflicts on its own | Only pursue after extraction precision is measured; suggestions must stay advisory and user-confirmed |
| Tool framework | Specified in section 10, not implemented | Tool registry, schemas, confirmation UI |
| Billing | Schema exists | A payment provider and webhooks |
| RLS | Documented, off by default | Set `echo.user_id` on every transaction, then enable |
| Email delivery | Tokens are stored, no sender | An SMTP or transactional email provider |

## Next three things, in order

1. Measure provider-assisted extraction precision against a labelled set of
   conversations before broadening automatic memory promotion.
2. Decide whether the API should expose soft-deleted memories: `list_memories`
   excludes `deleted_at` rows unconditionally, so `state="deleted"` can never
   match, and the UI has no way to show what was removed.
3. Decide whether to expose per-access history: `memory_access_logs` is written by
   retrieval and user-scoped, but no endpoint returns it, so the timeline can only
   show `last_accessed_at` rather than a history of surfacing events.

# Roadmap and current status

## What is implemented in this repository

- [x] Database schema for every module, with constraints, indexes and a migration
- [x] Authentication: register, login, refresh rotation, logout, password change
- [x] Chat: conversations, message history, non-streaming and SSE streaming endpoints
- [x] Memory engine: deterministic eligibility, provider-assisted structured
      extraction with source evidence/provenance, hybrid retrieval, ranking,
      provenance-safe ordered-token deduplication at creation and retrieval,
      versioning, soft delete, access logging and durable embedding/extraction
      outboxes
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
- [x] 32 backend tests, CI for backend and frontend

## What is deliberately not finished

| Gap | Why it is open | What it needs |
|---|---|---|
| Extraction precision evaluation | The provider pipeline is implemented, but its precision has not been measured against labelled conversations | Curated labelled conversation set, precision/recall review, and thresholds before broader automatic use |
| Semantic consolidation, contradiction and supersession handling | Automatic deduplication now suppresses only same-type, exact ordered-token matches and retains source observations; semantic paraphrases, changed facts and contradictions remain distinct | A reviewed merge policy, explicit supersession/conflict states, provenance-preserving history, and confirmation for ambiguous changes |
| Memory timeline view | Data supports it; UI is not built | Frontend work |
| Tool framework | Specified in section 10, not implemented | Tool registry, schemas, confirmation UI |
| Billing | Schema exists | A payment provider and webhooks |
| RLS | Documented, off by default | Set `echo.user_id` on every transaction, then enable |
| Email delivery | Tokens are stored, no sender | An SMTP or transactional email provider |

## Next three things, in order

1. Implement reviewed consolidation and contradiction handling with explicit
   supersession states and source-preserving history; never silently overwrite
   or delete conflicting memories.
2. Measure provider-assisted extraction precision against a labelled set of
   conversations before broadening automatic memory promotion.
3. Add database-backed lifecycle and cross-user integration tests for create,
   duplicate observation, update, confirm, archive, delete and retrieval.

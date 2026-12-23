# Roadmap and current status

## What is implemented in this repository

- [x] Database schema for every module, with constraints, indexes and a migration
- [x] Authentication: register, login, refresh rotation, logout, password change
- [x] Chat: conversations, message history, non-streaming and SSE streaming endpoints
- [x] Memory engine: deterministic eligibility, provider-assisted structured
      extraction with source evidence/provenance, hybrid retrieval, ranking
      (similarity + recency + importance + confidence), versioning, soft delete,
      access logging and durable embedding/extraction outboxes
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
| Cross-message deduplication, consolidation and contradiction detection | The current scheduled task only archives expired memories; creation-time and retrieval-time deduplication are incomplete | Provenance-preserving semantic/lexical deduplication, reviewed merge policy, and explicit conflict/supersession handling |
| Memory timeline view | Data supports it; UI is not built | Frontend work |
| Tool framework | Specified in section 10, not implemented | Tool registry, schemas, confirmation UI |
| Billing | Schema exists | A payment provider and webhooks |
| RLS | Documented, off by default | Set `echo.user_id` on every transaction, then enable |
| Email delivery | Tokens are stored, no sender | An SMTP or transactional email provider |

## Next three things, in order

1. Make memory deduplication consistent across creation and retrieval, including
   the no-embedding path, while preserving contradictory history and provenance.
2. Implement reviewed consolidation and contradiction handling; do not silently
   overwrite or delete conflicting memories.
3. Measure provider-assisted extraction precision against a labelled set of
   conversations before broadening automatic memory promotion.

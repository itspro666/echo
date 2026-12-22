# Roadmap and current status

## What is implemented in this repository

- [x] Database schema for every module, with constraints, indexes and a migration
- [x] Authentication: register, login, refresh rotation, logout, password change
- [x] Chat: conversations, message history, non-streaming and SSE streaming endpoints
- [x] Memory engine: classification, extraction to storage, hybrid retrieval,
      ranking (similarity + recency + importance + confidence), deduplication,
      versioning, soft delete, access logging
- [x] Model-assisted extraction: the local gate decides *whether* a message is
      about the user, the model rewrites it as a crisp memory and scores it, and
      the local signals are used instead if the provider is unavailable or
      vetoes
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
- [x] 72 backend tests and 11 frontend tests, plus lint, typecheck and an
      image build in CI

## What is deliberately not finished

| Gap | Why it is open | What it needs |
|---|---|---|
| Extraction precision measurement | The model pass is wired and unit-tested, but its output has not been measured against real conversations | A labelled set of turns, an eval script and an API key |
| Consolidation and contradiction detection | Scheduled task exists as a skeleton | Provider call plus merge policy review |
| Memory timeline view | Data supports it; UI is not built | Frontend work |
| Tool framework | Specified in section 10, not implemented | Tool registry, schemas, confirmation UI |
| Billing | Schema exists | A payment provider and webhooks |
| RLS | Documented, off by default | Set `echo.user_id` on every transaction, then enable |
| Email delivery | Tokens are stored, no sender | An SMTP or transactional email provider |

## Next three things, in order

1. Build the memory timeline and conversation search in the frontend.
2. Add the tool framework with one real tool (calendar), including the
   confirmation step, so the permission model is proven before more tools land.
3. Measure extraction precision against a labelled set of conversations and tune
   the prompt from the failures — the pass is wired, but "it runs" is not the
   same as "it is good".

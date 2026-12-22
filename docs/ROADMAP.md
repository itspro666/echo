# Roadmap and current status

## What is implemented in this repository

- [x] Database schema for every module, with constraints, indexes and a migration
- [x] Authentication: register, login, refresh rotation, logout, password change
- [x] Chat: conversations, message history, non-streaming and SSE streaming endpoints
- [x] Memory engine: classification, extraction to storage, hybrid retrieval,
      ranking (similarity + recency + importance + confidence), deduplication,
      versioning, soft delete, access logging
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
- [x] 42 backend tests and 11 frontend tests, plus lint, typecheck and an
      image build in CI

## What is deliberately not finished

| Gap | Why it is open | What it needs |
|---|---|---|
| Model-assisted memory extraction | The local classifier decides *whether* to remember; rewriting the memory crisply is a provider call | An API key, plus the extraction prompt and JSON schema |
| Consolidation and contradiction detection | Scheduled task exists as a skeleton | Provider call plus merge policy review |
| Memory timeline view | Data supports it; UI is not built | Frontend work |
| Tool framework | Specified in section 10, not implemented | Tool registry, schemas, confirmation UI |
| Billing | Schema exists | A payment provider and webhooks |
| RLS | Documented, off by default | Set `echo.user_id` on every transaction, then enable |
| Email delivery | Tokens are stored, no sender | An SMTP or transactional email provider |

## Next three things, in order

1. Wire the model-assisted extraction pass and measure memory precision against
   a labelled set of conversations.
2. Build the memory timeline and conversation search in the frontend.
3. Add the tool framework with one real tool (calendar), including the
   confirmation step, so the permission model is proven before more tools land.

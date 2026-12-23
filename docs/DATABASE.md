# Database

PostgreSQL 16 with the `pgvector` and `pg_trgm` extensions. Alembic owns every
schema change; nothing is altered by hand.

## Tables

| Table | Purpose | Key relationships |
|---|---|---|
| `users` | accounts, status, plan | root of every user-scoped row |
| `refresh_tokens` | hashed refresh tokens | `user_id` |
| `password_reset_tokens`, `email_verification_tokens` | single-use tokens | `user_id` |
| `user_consents` | what was accepted, when, which policy version | `user_id` |
| `audit_events` | append-only security trail | `user_id` (nullable) |
| `conversations` | chat threads | `user_id` |
| `messages` | turns, with token counts and JSONB metadata | `conversation_id`, `user_id` |
| `memories` | the durable facts, with vector embedding | `user_id`, `source_message_id` |
| `memory_versions` | content revisions and duplicate-source observations, with reason, actor and source provenance | `memory_id`, optional `source_message_id` and `source_conversation_id` |
| `memory_entities` | people, projects, topics | `user_id` |
| `memory_relationships` | typed edges between entities | `source_entity_id`, `target_entity_id` |
| `memory_access_logs` | why a memory was retrieved | `memory_id`, `message_id` |
| `goals`, `goal_milestones` | goals and their steps | `user_id`, `goal_id` |
| `mood_logs` | self-reported mood entries | `user_id` |
| `user_settings` | timezone, language, memory switches, provider | `user_id` (unique) |
| `subscriptions` | plan and billing state | `user_id` |
| `api_usage` | tokens per user per day per model | `user_id` |
| `background_jobs` | transactional outbox, dispatch leases, retries, and task errors | `user_id`, unique active-job `dedupe_key` |
| `notifications` | user-facing notices | `user_id` |
| `data_export_requests` | export queue and result | `user_id` |

## Indexes that matter

- `ix_memories_embedding_hnsw` — HNSW over `embedding vector_cosine_ops`, partial
  on `embedding IS NOT NULL`. Queries always filter by `user_id` first.
- `ix_memories_content_fts` — GIN over `to_tsvector('english', content)` for the
  lexical half of hybrid retrieval.
- `ix_memories_user_state`, `ix_memories_user_type`, `ix_memories_user_importance`
  — the Memory Center's filter paths.
- `ix_messages_conversation_created` — message history in order.
- `ix_memory_relationships_edge` — unique edge per (user, source, target, type).
- `ix_background_jobs_dispatch` — ready outbox work by type, status, and next available time.
- `uq_background_jobs_dedupe_key` — prevents multiple active embedding jobs for one memory.

## Why memory_type is a string, not an enum

Adding a memory type, provider or language must not require a schema change. The
allowed values live in `MEMORY_TYPES` in `app/models/memory.py` and are validated
in the service layer; the column stays a `varchar`. This keeps relational
integrity (foreign keys, checks on scores) without freezing the taxonomy.

## Embedding dimension

`memories.embedding` is `Vector(settings.embedding_dimensions)`. The provider
validates every returned vector against that number and raises a clear error on
mismatch. Changing embedding model means: new column dimension, new migration,
and a backfill job — documented here rather than discovered in production.

## Durable embedding outbox

Memory creation and content edits write a `memory_embedding` row into
`background_jobs` in the same database transaction as the memory change.
Celery Beat asks the dispatcher to publish ready rows every 30 seconds; the
dispatcher claims rows with `FOR UPDATE SKIP LOCKED` before sending them to
the `embeddings` queue.

The outbox stores the next retry time, dispatch/processing lease timestamps,
attempt count, and last failure type. Broker publication failures return the
job to `queued` with capped exponential backoff. Jobs left in
`dispatching`, `dispatched`, or `processing` beyond the 10-minute lease are
eligible for redispatch. Worker completion and embedding persistence share a
transaction, and a unique dedupe key allows a later content edit to create a
new job after the previous one is complete.

The Compose stack must run both the Celery worker and Celery Beat services.
When the embedding provider is not configured, outbox rows remain queued and
are dispatched after provider configuration becomes available.

## Row-Level Security (hardening, not yet enabled)

Application-level scoping is the primary control. RLS is the second line:

```sql
ALTER TABLE memories ENABLE ROW LEVEL SECURITY;

CREATE POLICY memories_owner ON memories
  USING (user_id = current_setting('echo.user_id', true)::uuid);

-- The API sets it per transaction:
--   SET LOCAL echo.user_id = '<uuid>';
```

Enable it after every query path sets the setting; enabling it earlier would
break the worker, which runs without a user context.

## Migrations

```bash
cd backend
alembic upgrade head                     # apply
alembic revision --autogenerate -m "..." # create
alembic downgrade -1                     # step back
```

`0001_initial_schema.py` creates the complete pre-deployment schema directly
from the ORM metadata, including the durable embedding outbox fields and
indexes, plus the pgvector/pg_trgm extensions and memory search indexes. Because
ECHO has no existing database or user data to preserve, keep the initial
migration aligned with the final first-deployment model rather than carrying
compatibility migrations for an undeployed schema.

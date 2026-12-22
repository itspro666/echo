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
| `memory_versions` | every content change, with reason and actor | `memory_id` |
| `memory_entities` | people, projects, topics | `user_id` |
| `memory_relationships` | typed edges between entities | `source_entity_id`, `target_entity_id` |
| `memory_access_logs` | why a memory was retrieved | `memory_id`, `message_id` |
| `goals`, `goal_milestones` | goals and their steps | `user_id`, `goal_id` |
| `mood_logs` | self-reported mood entries | `user_id` |
| `user_settings` | timezone, language, memory switches, provider | `user_id` (unique) |
| `subscriptions` | plan and billing state | `user_id` |
| `api_usage` | tokens per user per day per model | `user_id` |
| `background_jobs` | queued task state and errors | `user_id` |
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

`0001_initial_schema.py` is the snapshot of the model metadata, plus the
extension creation, the HNSW index and the full-text indexes. Later revisions are
generated normally.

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
| `memories` | durable facts, vector embedding, verification state and optional supersession pointer | `user_id`, `source_message_id`, `superseded_by_memory_id` |
| `memory_versions` | content revisions, duplicate observations and user-reviewed conflict events, with source and related-memory references | `memory_id`, optional `source_message_id`, `source_conversation_id`, `related_memory_id` |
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
- `ix_memories_superseded_by_memory_id` and `ix_memory_versions_related_memory_id`
  — explicit supersession links and auditable conflict-review history.
- `ix_messages_conversation_created` — message history in order.
- `ix_memory_relationships_edge` — unique edge per (user, source, target, type).
- `ix_background_jobs_dispatch` — ready outbox work by type, status, and next available time.
- `uq_background_jobs_dedupe_key` — prevents multiple active embedding jobs for one memory.

## Why memory_type is a string, not an enum

Adding a memory type, provider or language must not require a schema change. The
allowed values live in `MEMORY_TYPES` in `app/models/memory.py` and are validated
in the service layer; the column stays a `varchar`. This keeps relational
integrity (foreign keys, checks on scores) without freezing the taxonomy.

## User-reviewed conflict and supersession history

A memory may be flagged as `disputed` only through an authenticated, user-initiated
review of a pair of same-type, same-owner memories. The flag operation retains
both memory rows and their source references, lowers their confidence while
unresolved, and adds a `memory_versions` event for each side with a
`related_memory_id` pointing to the other record.

The user resolves the pair explicitly:

- `keep_both` marks both records user-confirmed and active.
- `supersede_related` keeps the memory identified by the route as the current
  fact, marks the related record `superseded`, and stores the selected
  replacement in `memories.superseded_by_memory_id`.

Both decisions append source-preserving version events. A superseded memory's
content and original source IDs are not overwritten or deleted. The
`GET /api/v1/memories/{memory_id}/versions` endpoint exposes version events,
their source IDs, and the related memory ID to the owning user. Unresolved
disputed memories are excluded from retrieval and automatic duplicate targets,
but remain visible in the Memory Center for user review.

The workflow does not infer contradictions or merge paraphrases automatically.
The user selects the pair and confirms the resolution.

## Soft deletion

Deleting a memory sets `state = 'deleted'` and `deleted_at` in one step; the row,
its content, its source references and its `memory_versions` history all remain.
Deletion is auditable, not destructive.

`GET /api/v1/memories` keeps deleted rows out of every ordinary listing,
including one with no `state` filter. They are returned only when the owner asks
for them explicitly with `state=deleted`, which lists that user's deleted
memories and nothing else.

Being listed does not restore anything. A deleted memory stays deleted: it is
excluded from retrieval, from duplicate targets, from conflict flagging and
resolution, and from the edit and confirm paths, all of which require an active
record. There is no undelete endpoint, and no retention job removes the rows.

## Account deletion

`DELETE /api/v1/settings/account` locks the account immediately
(`account_status = 'pending_deletion'`, `deleted_at` set) and, in the same
transaction, queues one `background_jobs` row of type `account_purge`. The job's
unique `dedupe_key` (`account_purge:<user id>`) means repeated requests cannot
create a second row, and the first `deleted_at` timestamp is kept, so the grace
period is anchored to the original request.

The purge itself runs 30 days later (`ACCOUNT_PURGE_GRACE` in
`app/services/account_service.py`): Celery Beat sweeps due rows every 30 seconds
and the worker deletes the account. That single `DELETE FROM users` is enough
because every user-owned foreign key is `ON DELETE CASCADE` — memories, versions,
entities, relationships, conversations, messages, goals, milestones, mood logs,
settings, subscriptions, usage counters, notifications, export requests, refresh
tokens, consents and the account's own background jobs all go with it. No
constraint is disabled and no other user's rows are reachable from that
statement.

`audit_events.user_id` is the one exception: it is `ON DELETE SET NULL`, so the
audit trail survives the purge with no owner attached. The purge job row is
detached the same way before the delete — its `user_id` becomes NULL — so the
record that the purge ran, with its status and `finished_at`, outlives the
account.

A failed purge is never recorded as completed: the transaction rolls back, the
job returns to `queued` with an exponential backoff, `last_error` holds only the
exception class, and after five attempts the job is marked `failed` for
inspection. Re-running a completed job is a no-op.

## Audit events

`audit_events` is append-only: one row per security-relevant action, written by
`app/services/audit_service.py` in the same transaction as the operation it
describes, so an event exists exactly when that operation does. The actor is a
user id, or `NULL` for a system action; `metadata` carries identifiers and counts
only.

| Action | Actor | Resource | Metadata |
|---|---|---|---|
| `user.registered` | the new user | `user` | — |
| `account.deletion_requested` | the requesting user | `user` | `grace_days` |
| `account.purged` | `NULL` (system worker) | `user` | `actor`, `purge_job_id`, `rows_deleted` |
| `account.purge_failed` | the account's user | `user` | `actor`, `purge_job_id`, `attempts`, `error_type`, `terminal` |
| `export.requested` | the requesting user | `data_export_request` | `format` |

`user_id` is `ON DELETE SET NULL`, so an account purge removes the account and
leaves its audit history behind, detached — the purge completion event is written
with `user_id = NULL` for the same reason, and the account it refers to is named
by `resource_id` rather than by a foreign key.

There is no `export.completed` event: nothing builds an export archive yet
(audit finding D1), and an event must never claim an operation that did not
happen. Failure rows carry the exception class only, never its message, and no
row stores content, credentials or tokens. A repeated deletion request that
queues no new job writes no second event; each failed purge attempt writes one
failure row, bounded by the five-attempt retry cap.

## Data export lifecycle

`data_export_requests` is the whole state machine; there is no second job table.

| Status | Meaning | Set by |
|---|---|---|
| `requested` | accepted, waiting for a worker (or waiting for a retry) | the request endpoint, and the worker after a retryable failure |
| `processing` | a worker is building the archive; `started_at` marks the claim | `build_user_export` |
| `completed` | archive stored and verified; `storage_key`, `archive_size_bytes`, `completed_at`, `expires_at` set | `build_user_export`, after the storage check |
| `failed` | terminal; `failure_reason` holds the exception class only | the worker after `EXPORT_MAX_ATTEMPTS`, or an account that is no longer active |
| `expired` | the download window has passed and the file is gone | `purge_expired_exports` |

`started_at` is a lease: the dispatcher claims a row by setting it, so a second
sweep inside the ten-minute window cannot publish the same request twice, and a
row whose lease has expired is picked up again. `POST /settings/export` reuses a
request that is still `requested` or `processing` instead of queueing a second
archive. `GET /settings/export/{id}/download` answers `404` for an export that is
missing or belongs to someone else, and `409` for one that is unfinished, failed
or expired.

The archive is a ZIP with one JSON file per domain (`profile`, `settings`,
`memories`, `memory_versions`, `entities`, `relationships`, `conversations`,
`messages`, `goals`, `mood`) plus `manifest.json`. Every field is named
explicitly: password hashes, tokens, API keys, consents, audit events and job
rows are not exported, and no model is serialised wholesale.

### Export archive storage

Archives are files on the API host, in `ECHO_EXPORT_STORAGE_DIR` (default
`var/exports`, ignored by git). The key is the export request's UUID plus `.zip`
and nothing else; `export_storage.path_for` rejects any key that is not a plain
file name inside that directory, so a stored value cannot become a path outside
it. Files are written to a temporary name, flushed, `chmod 600`, then renamed, so
a partial archive is never visible under its final name; the stored size is read
back and compared before the request is marked completed. Nothing serves the
directory — the only way to a file is the authenticated download endpoint.
Expiry is `ECHO_EXPORT_EXPIRY_DAYS` (default 7), a conservative policy default
because the specification names no duration. `purge_expired_exports` (hourly)
marks expired rows and deletes their files; the account purge deletes a user's
archives after the transaction that removes the account commits.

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

## Migrations and how the tests build a schema

`alembic/versions/0001_initial_schema.py` is a frozen snapshot: every table,
column, constraint and index is written out in it. A revision that rebuilt
itself from `Base.metadata` would absorb every later model change and stop being
a record of what was deployed, so revisions here are explicit DDL and a model
change needs its own revision (`alembic revision --autogenerate`).

Three indexes are PostgreSQL-specific and cannot be expressed portably, so the
migration issues them as raw SQL after the tables: `ix_memories_embedding_hnsw`
(HNSW over the vector column), `ix_memories_content_fts` (GIN over
`to_tsvector`) and `ix_messages_content_trgm` (GIN with `gin_trgm_ops`). They
exist in the database and not on the ORM metadata, so the schema-parity test
allows exactly those three names and nothing else.

### The test database

`tests/conftest.py` builds the schema the tests run against by applying the
migration chain, not by `create_all`:

1. derive a throwaway database name from `ECHO_DATABASE_URL` (`<name>_test`),
   dropping any leftover of that name and creating it fresh;
2. run `alembic upgrade head` against it in a subprocess, exactly as CI does;
3. run the suite against the migrated schema;
4. drop it again when the session ends.

A developer's own database is never migrated or dropped — only a name ending in
`_test` is created or removed. Migrations need the `vector` and `pg_trgm`
extensions; without them the migration fails, and the database-backed tests are
skipped with a message naming the missing extension. With
`ECHO_TEST_REQUIRE_DATABASE=1` (CI) that same situation is a failure, so a CI
run cannot silently pass without running the migrations.

`tests/test_migrations.py` then checks the chain itself: one head, every
revision resolvable, the database at that head, both extensions installed, the
tables equal to the modelled tables, the three raw-SQL indexes present, the
`ON DELETE` rules the account-deletion and audit lifecycle depends on, and
`compare_metadata` reporting no drift between the migrated schema and the ORM.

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

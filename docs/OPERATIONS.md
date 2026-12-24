# ECHO — Running and Verifying the Stack

This is the operational companion to `docs/ARCHITECTURE.md`: what the Compose
project runs, which settings the processes must agree on, and what was actually
exercised at runtime.

## Services

| Service | Image / build | Port | Purpose |
|---|---|---|---|
| `db` | `pgvector/pgvector:pg16` | 5432 | PostgreSQL with `vector` and `pg_trgm`; volume `pgdata` |
| `redis` | `redis:7-alpine` | 6379 | Celery broker and result backend; volume `redisdata` |
| `backend` | `backend/Dockerfile` | 8000 | FastAPI; runs `alembic upgrade head` then uvicorn; volume `exportdata` |
| `worker` | `backend/Dockerfile` | — | Celery worker on the `memory,embeddings` queues; volume `exportdata` |
| `beat` | `backend/Dockerfile` | — | Celery Beat; the schedule lives in `app/workers/celery_app.py` |
| `frontend` | `frontend/Dockerfile` | 5173 | `vite build` then `vite preview` of the production bundle |

`backend`, `worker` and `beat` wait for `db` and `redis` to be **healthy**, not
merely started. Each has a health check: the API on `/api/v1/health/ready` (a
real database query), the worker on `celery inspect ping`, the beat on its pid
file.

## Settings the processes must agree on

- `ECHO_ENV` — passed to `backend`, `worker` and `beat` as
  `${ECHO_ENV:-development}`. A deployment that should behave as production sets
  `ECHO_ENV=production` in `.env`; in production `/docs`, `/redoc` and
  `/openapi.json` are not served and `ECHO_DEBUG=true` is refused at startup.
- `ECHO_DATABASE_URL` and `ECHO_REDIS_URL` — identical for all three, pointing
  at the Compose service names `db` and `redis`.
- `ECHO_EXPORT_STORAGE_DIR` — `/app/var/exports` for the API **and** the worker,
  backed by the `exportdata` volume. The worker writes an archive and the API
  serves it, so both must see one directory; without the shared volume every
  download would fail with "archive is not available".
- `VITE_API_BASE_URL` — a **build argument** of the frontend image, because Vite
  inlines `VITE_*` variables at build time.

## Runtime verification (D8)

Performed against the real processes — PostgreSQL 16.2 with `pgvector`, a Redis
server, a Celery worker on `memory,embeddings`, Celery Beat, and uvicorn started
with `ECHO_ENV=production`. Docker was **not** available in the verification
environment, so the Compose project itself was not started; its configuration is
checked by `backend/tests/test_deployment_config.py` instead, and everything the
Compose services run was exercised natively.

Verified at runtime:

- Beat loaded the schedule and sent the four dispatchers every 30 s
  (`dispatch-user-export-outbox`, `dispatch-account-purge-outbox`,
  `dispatch-memory-extraction-outbox`, `dispatch-memory-embedding-outbox`).
- The worker registered 12 tasks, consumed them and wrote correct database state.
- Export: `POST /settings/export` → Beat dispatch → worker built and stored the
  ZIP → `GET /settings/export/{id}/download` returned the archive to its owner,
  with the manifest, the owner's data, no other user's data and no password
  hash; another user got 404.
- Expiry: a finished export with a past `expires_at` was marked `expired`, its
  file removed, and a second run changed nothing.
- Account deletion: `DELETE /settings/account` → durable purge job → Beat
  dispatch → worker purge → user and owned rows gone, audit events retained with
  no owner, another user untouched, login refused.
- Recovery: an export row left in `processing` with an expired lease was
  re-published by the dispatcher and completed.
- Production mode: `/api/v1/health` reported `env: production`,
  `/api/v1/health/ready` answered, `/docs`, `/redoc` and `/openapi.json` were 404.
- Logs from the API, worker and Beat contained no secret, connection string or
  user content.

## Configuration reference

`.env.example` lists every setting the backend reads, including the two that were
missing until D5:

| Setting | Default | Effect |
|---|---|---|
| `ECHO_API_PREFIX` | `/api/v1` | the path every route is mounted under; `VITE_API_BASE_URL` must match it |
| `ECHO_DB_ECHO` | `false` | logs every SQL statement — verbose, development only |
| `ECHO_EXPORT_STORAGE_DIR` | `var/exports` | private directory for export archives, shared by API and worker |
| `ECHO_EXPORT_EXPIRY_DAYS` | `7` | how long a finished archive stays downloadable |

`backend/tests/test_env_example.py` fails if a setting is added to the model
without an entry in the example, and proves both of the newly documented settings
behave as described.

## Restart procedures

- **API**: `docker compose restart backend`. Migrations run on start
  (`alembic upgrade head`), so a restart applies any new revision first.
- **Worker / Beat**: `docker compose restart worker beat`. Both are safe to
  restart at any time: a request whose lease expired is picked up by the next
  dispatcher sweep, and a completed job is never redone.
- **Database / Redis**: `docker compose restart db redis`. Data lives in the
  `pgdata` and `redisdata` volumes; export archives live in `exportdata` and
  survive every restart of the containers.

## Backup and restore

The database is the only state that needs a backup procedure; export archives are
derivable from it and expire after seven days.

```sh
# backup (inside the db container, or against the published port)
docker compose exec db pg_dump -U echo -Fc -d echo -f /tmp/echo-$(date +%F).dump
docker compose cp db:/tmp/echo-$(date +%F).dump ./backups/

# restore into a fresh database, then point ECHO_DATABASE_URL at it
docker compose exec db createdb -U echo echo_restore
docker compose exec -T db pg_restore -U echo -d echo_restore --no-owner < ./backups/echo-YYYY-MM-DD.dump
```

Demonstrated locally: `pg_dump -Fc` of the runtime database, `pg_restore` into a
fresh `echo_restore` database, then the same counts on both sides (users 2,
memories 2, audit events 10) and `alembic_version` at `0002`. A restore carries
the schema and `alembic_version` with it, so `alembic upgrade head` afterwards is
a no-op on a current dump and applies any later revision on an older one.

## The AI provider: local Ollama by default

ECHO runs against local models and needs no paid API key. Ollama serves both
models on one port:

```sh
ollama pull qwen3.5:4b              # chat + memory extraction
ollama pull nomic-embed-text:latest # embeddings, 768 dimensions
ollama serve                        # http://localhost:11434
```

| Setting | Default | Meaning |
|---|---|---|
| `ECHO_AI_PROVIDER` | `ollama` | `ollama` (local) or `openai` (needs `ECHO_OPENAI_API_KEY`) |
| `ECHO_OLLAMA_BASE_URL` | `http://localhost:11434` | native Windows/macOS/Linux runs |
| `ECHO_OLLAMA_EXTRACTION_MODEL` | `qwen3.5:4b` | chat and structured memory extraction |
| `ECHO_OLLAMA_EMBEDDING_MODEL` | `nomic-embed-text:latest` | embeddings |
| `ECHO_EMBEDDING_DIMENSIONS` | `768` | must match the model and `memories.embedding` |

**Windows (native):** `http://localhost:11434`, as above.
**Docker:** the API and worker containers reach the host through
`http://host.docker.internal:11434`; Compose sets that default and adds the
`host-gateway` mapping Linux needs. Never publish Ollama's port to the internet.

**Thinking is off.** Every chat request carries `think: false`. If a server
rejects that parameter the provider retries once without it and remembers for
the rest of the process; the reply is read from `message.content` only, and
`message.thinking` is never read, logged or stored. A response that contains
only reasoning and no answer is an error.

**Output is bounded per task** (`app/providers/limits.py`): extraction and
entity extraction 256 tokens, classification 128, summaries 256, normal
responses 512, long summaries 768, capped at 2048. Each call sends the ceiling
as `options.num_predict`, and a caller can override it per request.

**Embeddings are 768-dimensional.** Migration 0003 moved `memories.embedding`
from `vector(1536)` to `vector(768)`; a vector of any other length is refused
before it reaches the database, and the HNSW index was rebuilt for the new type.
Switching back to a 1536-dimensional OpenAI embedding model needs a new migration.

**Health and failure.** `GET /api/v1/health/ready` reports the configured
provider. An unreachable Ollama or a missing model produces a clear error naming
the address or the `ollama pull` command — never a silent fall back to a paid
API. The extraction and embedding dispatchers report `waiting_for_provider` only
when the selected provider is genuinely unusable (OpenAI without a key).

**Extraction evaluation.** `python -m app.services.memory_engine.evaluation`
runs against whichever provider is configured. It was **not** run: no Ollama
server is reachable from the build environment, and reporting a score without
real inference would be fabricated.

### Limits of that verification

- Docker and Compose were unavailable: container startup, image builds, volume
  mounts and inter-container networking are **not** runtime-verified. The
  configuration that would break them is asserted in tests.
- The Redis available was 6.2.14, not the `redis:7-alpine` image.
- `pg_trgm` is missing from the PostgreSQL build used locally, so the two
  statements that create it were skipped when migrating the verification
  database; CI applies the full chain against `pgvector/pgvector:pg16`.
- Grace periods were not waited out: the 30-day purge and the 7-day expiry were
  made due with a direct database update, leaving the production constants
  unchanged.

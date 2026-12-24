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

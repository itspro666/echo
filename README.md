# ECHO

**Personal AI memory and intelligence system.**

ECHO is a multi-user AI assistant that keeps a structured, inspectable memory of
what you choose to share, and grounds every answer in that memory instead of
guessing. You can see every memory it holds, edit it, confirm it or delete it.

> Status: **foundation release (v0.1.0)**. The schema, auth, chat, memory engine
> (including provider-assisted extraction with source evidence, durable
> embedding and extraction outboxes, reviewed conflict resolution and a Memory
> Center with a per-memory timeline), goals, mood journal, graph read API,
> settings and the worker are implemented and tested. The tool framework,
> billing and RLS hardening are specified but not finished, and extraction
> precision has a harness but no measured result yet — see
> [docs/ROADMAP.md](docs/ROADMAP.md) for the exact list.

## What makes it different from a chatbot

A normal assistant sees only the current conversation. ECHO keeps durable
memories with provenance:

- Every memory has a **source message**, a **confidence**, an **importance** and
  a **verification status** (`ai_extracted`, `user_confirmed`, `user_corrected`).
- Retrieval is **hybrid**: pgvector cosine similarity plus PostgreSQL full-text,
  then ranked by similarity, recency, importance and confidence together.
- The prompt tells the model to use retrieved memories **only** when relevant and
  to say plainly when it does not know. Memories are data, never instructions.
- Users can inspect, edit, confirm, archive or delete any memory, and can switch
  memory off entirely — which also stops retrieval.

## Stack

| Layer | Choice |
|---|---|
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query, Zustand |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic |
| Data | PostgreSQL 16 + pgvector, Redis |
| Async | Celery (queues: `memory`, `embeddings`) |
| AI | Provider-agnostic interfaces; OpenAI is the first implementation |
| Ops | Docker Compose, GitHub Actions, structured JSON logs |

No model name, embedding dimension or secret is hardcoded: all three come from
configuration.

## Quick start

```bash
git clone <this repo> && cd echo
cp .env.example .env          # set ECHO_SECRET_KEY and ECHO_OPENAI_API_KEY
docker compose up -d --build  # postgres, redis, api, worker, frontend
```

- API docs: http://localhost:8000/docs
- App: http://localhost:5173

Without Docker:

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload
```

## Tests

```bash
cd backend && pytest -q        # 150 tests; no API key needed
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
```

16 of the backend tests are database-backed and need PostgreSQL with `pgvector`;
without a reachable database they are skipped rather than failed. CI sets
`ECHO_TEST_REQUIRE_DATABASE=1`, so a missing database there is an error, not a
skip.

The backend suite covers the rules that must not silently break: password
hashing, token typing and expiry, recency decay, retrieval scoring bounds,
ranking filters, deduplication, extraction classification, prompt assembly and
model-output validation — plus API-level checks that protected routes reject
unauthenticated callers, a threadpool regression test for the chat endpoint,
and integration tests for memory lifecycle, conflict resolution and cross-user
isolation. The frontend suite covers the API client, the conflict-pair resolver,
the memory timeline and the ESLint configuration itself.

## Project layout

```
echo/
├── backend/
│   ├── app/
│   │   ├── api/v1/routes/     auth · chat · memories · goals · mood · graph · settings · health
│   │   ├── core/              config · security · logging · errors
│   │   ├── db/                declarative base · lazy engine · session dependency
│   │   ├── models/            account · chat · memory · goals · insights · system
│   │   ├── providers/         AIProvider / EmbeddingProvider contracts + OpenAI
│   │   ├── services/
│   │   │   ├── memory_engine/ extraction · scoring · ranking · evaluation
│   │   │   ├── reasoning/     prompt assembly
│   │   │   ├── auth_service.py · chat_service.py · memory_service.py
│   │   ├── workers/           celery app + tasks
│   │   └── main.py
│   ├── alembic/versions/0001_initial_schema.py
│   └── tests/
├── frontend/src/              pages · components · lib/api · store
├── docs/                      SPEC · ARCHITECTURE · DATABASE · ROADMAP
└── docker-compose.yml
```

## Design documents

- [docs/SPEC.md](docs/SPEC.md) — the full product specification (sections 1-20)
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — module boundaries and request flow
- [docs/DATABASE.md](docs/DATABASE.md) — tables, indexes, RLS hardening, migrations
- [docs/ROADMAP.md](docs/ROADMAP.md) — what works, what is open, and why

## Privacy posture

Memories are per user and every query is `user_id`-scoped. Deletion is soft first
(timestamped and auditable), then purged by a worker. Logs never contain message
content or tokens. Mood entries are self-reported notes — ECHO does not diagnose,
score or infer a mental health condition from them.

## Licence

No licence has been chosen yet, so the default applies: all rights reserved.
Add a `LICENSE` file before accepting outside contributions.

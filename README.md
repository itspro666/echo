# ECHO

**Personal AI memory and intelligence system.**

ECHO is a multi-user AI assistant that keeps a structured, inspectable memory of
what you choose to share, and grounds every answer in that memory instead of
guessing. You can see every memory it holds, edit it, confirm it or delete it.

> Status: **foundation release (v0.1.0)**. The schema, auth, chat, memory engine
> (including the model-assisted extraction pass), goals, mood journal, graph read
> API, settings and worker are implemented and tested. The tool framework,
> billing and RLS hardening are specified but not finished — see
> [docs/ROADMAP.md](docs/ROADMAP.md) for the exact list.

## What makes it different from a chatbot

A normal assistant sees only the current conversation. ECHO keeps durable
memories with provenance:

- Every memory has a **source message**, a **confidence**, an **importance** and
  a **verification status** (`ai_extracted`, `user_confirmed`, `user_corrected`).
- Extraction is two-stage: a cheap local classifier decides *whether* a message
  is about the user, then the model rewrites it as a memory that will still make
  sense in a year and scores it. Its output is validated and clamped, it can veto
  but never invent, and if the provider is down the local signals are used
  instead — a bad API day costs quality, not memories.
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
- App: http://localhost:5173 — a static build served by nginx, which proxies
  `/api` to the backend on the same origin (no CORS in the request path)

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
cd backend && pytest -q        # 72 tests, no database or API key needed
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
```

The backend suite covers the rules that must not silently break: password
hashing, token typing and expiry, recency decay, retrieval scoring bounds,
ranking filters, deduplication, extraction classification and prompt assembly,
model-output validation (clamped scores, invented memory types, vetoes) —
plus API-level checks that protected routes reject unauthenticated callers, and
that the provider path works from a threadpool route, an event loop and a Celery
worker (the three contexts ECHO actually calls it from).

The frontend suite covers the API client: token storage, the error envelope, the
single refresh-and-retry on 401 (including that a failing refresh clears the
tokens instead of looping) and the server-sent-event frame parsing behind
streaming chat.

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
│   │   │   ├── memory_engine/ extraction · scoring · ranking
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

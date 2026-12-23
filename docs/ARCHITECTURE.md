# Architecture

ECHO is a modular monolith: one FastAPI deployable, one Celery worker, one
PostgreSQL database with pgvector, one Redis instance.

```
                     ┌──────────────────────────┐
  React (Vite)  ───► │  FastAPI  /api/v1        │
  TanStack Query     │  auth · chat · memories  │
  Zustand            │  goals · mood · graph    │
                     └───────┬──────────┬───────┘
                             │          │
              ┌──────────────▼──┐   ┌───▼─────────────────┐
              │ Reasoning layer │   │ Memory engine       │
              │ prompt + model  │   │ extract · rank      │
              └────────┬────────┘   │ dedup · retrieve    │
                       │            └───┬─────────────────┘
              ┌────────▼────────┐       │
              │ Provider layer  │       │
              │ AIProvider      │       │
              │ EmbeddingProvider│      │
              └────────┬────────┘       │
                       │                │
              ┌────────▼────────────────▼──────┐
              │ PostgreSQL 16 + pgvector        │
              │ + Redis (Celery broker)         │
              └─────────────────────────────────┘
```

## Request flow for one message

1. `POST /chat` authenticates the caller and resolves the conversation.
2. The user message is persisted **before** the model is called, so a provider
   failure never loses the user's words.
3. The memory engine embeds the message, retrieves candidates with a hybrid
   query (vector distance + full-text, always `user_id`-scoped), then ranks them
   by similarity, recency, importance and confidence.
4. The reasoning layer assembles the prompt: static identity, retrieved
   memories, active goals, recent history, local time, current message.
5. The provider returns text; the assistant message is stored with the ids of
   the memories that grounded it.
6. A local classifier decides whether the turn produced something memorable; if
   so a memory is created (with deduplication against existing memories).

## Module boundaries

| Module | Owns | Never does |
|---|---|---|
| `api/` | HTTP shape, auth dependency, status codes | business rules |
| `services/` | orchestration, persistence rules | HTTP concerns |
| `services/memory_service.py` | owner-scoped memory persistence, version history, and reviewed conflict/supersession operations | HTTP concerns |
| `services/memory_engine/` | pure scoring, ranking, dedup, classification | database access |
| `providers/` | vendor SDKs, retries, usage accounting | prompt text |
| `models/` | schema and constraints | queries |
| `workers/` | background jobs, retention, exports | serving requests |

## Why a modular monolith

The product has one write path (a chat turn), one read path (memory retrieval)
and one background queue. Splitting that into services now would add network
failure modes, distributed transactions and deployment overhead without removing
any real bottleneck. The module boundaries above are where a split would happen
if one is ever justified.

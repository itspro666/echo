ECHO — MASTER PRODUCT DEVELOPMENT PROMPT

1. ROLE AND RESPONSIBILITY

Act as a principal software architect, senior AI engineer, backend engineer, frontend engineer, database architect, security engineer and DevOps engineer.

Your responsibility is to design and develop ECHO, a production-grade, multi-user SaaS application called:

ECHO — Personal AI Memory & Intelligence System

This is a completely new and independent project.

Do not reuse code, databases, configurations, repositories, infrastructure or project-specific logic from any other existing project.

You must approach ECHO as a real commercial software product that will eventually serve real users.

Do not build a basic chatbot demonstration or a simple CRUD application.

Build a complete, maintainable, secure, scalable and extensible AI platform.

Primary objective

Create an AI system that can:

- Understand its users over time.
- Remember meaningful information from previous conversations.
- Retrieve relevant memories when answering questions.
- Connect related memories, people, events and goals.
- Understand user preferences and context.
- Maintain continuity between separate conversations.
- Help users organize their knowledge and personal goals.
- Provide transparent control over stored memories.
- Protect personal information and user privacy.

The AI must not pretend to remember information that was never stored or retrieved.

All memory-based responses must be grounded in actual available memory.

---

2. PRODUCT VISION

ECHO is a personal intelligence platform built around persistent, contextual memory.

Traditional chatbots primarily respond using the current conversation and a limited amount of recent context.

ECHO should maintain a structured understanding of information that users voluntarily share over time.

Example:

Month 1:
User: I am learning Python because I want to become a backend developer.

ECHO:

- Identifies a learning preference.
- Extracts the backend development goal.
- Creates a relevant memory.
- Associates Python with the user's learning goal.

Month 2:
User: I completed Python fundamentals.

ECHO:

- Identifies progress toward the existing goal.
- Updates the relevant progress information.
- Links the new event to the existing goal.

Month 3:
User: What should I learn next?

ECHO:

- Retrieves the previous goal.
- Retrieves the Python learning progress.
- Considers the user's existing knowledge.
- Provides a contextually relevant recommendation.

This is the central product experience.

The user should feel continuity without needing to explain their entire history repeatedly.

---

3. PRODUCT PRINCIPLES

Follow these principles throughout development.

1. Memory must be useful, not indiscriminate.
2. User privacy must be a first-class architectural requirement.
3. Every user's data must remain isolated.
4. AI-generated memories must be distinguishable from user-confirmed facts.
5. Memory retrieval must use relevance, recency and importance.
6. The AI must communicate uncertainty instead of inventing memories.
7. Users must have control over their personal information.
8. The system must support multiple AI providers.
9. The application must be modular and testable.
10. Every important operation must be observable and auditable.
11. Avoid unnecessary complexity and premature microservices.
12. Do not sacrifice security for convenience.

---

4. TECHNOLOGY STACK

Use the following recommended technology stack.

Frontend

- React
- TypeScript
- Vite
- Tailwind CSS
- React Router
- TanStack Query
- Zustand for suitable client-side state
- Reusable component architecture

Backend

- Python 3.12+
- FastAPI
- Pydantic
- SQLAlchemy 2.x
- Alembic
- PostgreSQL
- pgvector
- Redis
- Celery for background processing

AI infrastructure

- Provider-independent LLM integration.
- OpenAI API as an initial supported provider.
- Configurable embedding provider.
- Structured JSON output for memory extraction.
- Semantic memory retrieval.
- Hybrid search using vector similarity and PostgreSQL full-text search.
- Model-independent prompt construction.

Never hardcode a model name throughout the application.

All model configurations must be centrally managed.

Infrastructure

- Docker
- Docker Compose
- Nginx or an appropriate production reverse proxy
- Environment-based configuration
- Structured application logging
- Automated testing
- CI/CD pipeline

Use stable, compatible dependencies. Pin production dependency versions and document upgrades.

---

5. SYSTEM ARCHITECTURE

Build ECHO initially as a modular monolith.

Do not introduce microservices unless an actual scaling or operational requirement justifies them.

Separate the following backend modules:

A. Authentication module

Responsible for:

- Registration.
- Login.
- Logout.
- Password reset.
- Email verification.
- Session management.
- Token refresh.
- Account management.

B. Conversation module

Responsible for:

- Conversation creation.
- Message storage.
- Conversation history.
- Message editing.
- Conversation deletion.
- Streaming responses.
- Conversation search.

C. Memory engine

Responsible for:

- Memory extraction.
- Memory classification.
- Embedding generation.
- Semantic retrieval.
- Hybrid search.
- Memory ranking.
- Memory deduplication.
- Memory updates.
- Memory consolidation.
- Memory deletion.

D. Reasoning engine

Responsible for:

- Context construction.
- Prompt assembly.
- Memory selection.
- AI model execution.
- Tool selection.
- Response validation.
- Citation and memory provenance.

E. Goal engine

Responsible for:

- Goal creation.
- Milestones.
- Progress tracking.
- Goal updates.
- Goal completion.
- Historical progress.

F. Mood journal module

Responsible for:

- User-initiated mood logging.
- Mood history.
- Personal reflections.
- Optional pattern summaries.

Never diagnose mental health conditions or infer a medical condition from mood entries.

G. Knowledge graph module

Responsible for:

- Entities.
- Relationships.
- Connections between memories.
- People, projects, events and goals.
- Relationship traversal.

H. Privacy and settings module

Responsible for:

- Memory inspection.
- Memory editing.
- Memory deletion.
- Data export.
- Consent management.
- AI provider settings.
- Account deletion.

I. Background processing module

Responsible for:

- Embedding generation.
- Memory extraction.
- Summarization.
- Deduplication.
- Memory consolidation.
- Retention policies.
- Retry handling.

---

6. DATABASE ARCHITECTURE

Use PostgreSQL as the primary database and pgvector for vector storage.

Create proper normalized database structures with foreign keys, constraints, indexes and migrations.

The database must support multiple users from the beginning.

All user-owned records must be associated with a user ID.

Implement tenant isolation at both the application and database levels. Consider PostgreSQL Row-Level Security as an additional protection.

Required tables

users

Fields:

- id
- name
- email
- password_hash
- email_verified
- account_status
- subscription_plan
- created_at
- updated_at
- deleted_at

conversations

Fields:

- id
- user_id
- title
- status
- created_at
- updated_at

messages

Fields:

- id
- conversation_id
- user_id
- role
- content
- token_count
- metadata JSONB
- created_at
- updated_at

memories

Fields:

- id
- user_id
- content
- summary
- memory_type
- importance_score
- confidence_score
- source_message_id
- source_conversation_id
- embedding
- created_at
- updated_at
- last_accessed_at
- expires_at
- deleted_at

Memory types should include:

- Personal facts.
- Preferences.
- Goals.
- Experiences.
- Important events.
- Knowledge.
- Decisions.
- Relationships.
- Learning progress.
- User-confirmed patterns.

goals

Fields:

- id
- user_id
- title
- description
- status
- priority
- target_date
- progress_percentage
- created_at
- updated_at

goal_milestones

Fields:

- id
- goal_id
- title
- description
- status
- completed_at
- created_at

mood_logs

Fields:

- id
- user_id
- mood_score
- optional emotion_label
- optional user_note
- created_at

memory_entities

Fields:

- id
- user_id
- name
- entity_type
- description
- metadata JSONB
- created_at
- updated_at

memory_relationships

Fields:

- id
- user_id
- source_entity_id
- target_entity_id
- relationship_type
- confidence_score
- created_at

memory_access_logs

Fields:

- id
- user_id
- memory_id
- access_reason
- created_at

user_settings

Fields:

- id
- user_id
- timezone
- preferred_language
- memory_enabled
- personalization_enabled
- ai_provider
- model_preferences JSONB
- created_at
- updated_at

subscriptions

Fields:

- id
- user_id
- plan
- billing_status
- provider_customer_id
- provider_subscription_id
- current_period_start
- current_period_end
- created_at
- updated_at

Additional tables

Add appropriate tables for:

- Refresh tokens or sessions.
- Password reset tokens.
- Email verification tokens.
- User consent records.
- API usage and quotas.
- Background job tracking.
- Notifications.
- Audit events.
- Memory versions and change history.
- Data export requests.

Do not blindly create one giant table.

Use appropriate relationships and indexes.

Database requirements

1. Enable pgvector.
2. Select the embedding dimension based on the configured embedding model.
3. Do not assume all embedding models have the same dimensions.
4. Use vector indexes appropriate to the selected distance metric and dataset size.
5. Implement efficient user-scoped queries.
6. Add indexes on frequently filtered columns.
7. Use database transactions for multi-step operations.
8. Add Alembic migrations for all schema changes.
9. Never modify the database manually in production.
10. Ensure migrations are safe, repeatable where appropriate and documented.

IMPORTANT:

Adding another memory type, AI provider or supported language must not require unnecessary database schema redesign.

Use extensible metadata and controlled type registries where appropriate, without sacrificing relational integrity.

---

7. MEMORY INTELLIGENCE ENGINE

This is the most important subsystem in ECHO.

Build it as an independent, reusable service.

7.1 Memory extraction

After a meaningful user interaction, analyze the conversation and determine whether useful long-term information exists.

Extract:

- Important facts.
- User preferences.
- Long-term goals.
- Important decisions.
- Significant experiences.
- Learning progress.
- Explicitly stated relationships.
- Relevant personal context.

Do not save every message as a permanent memory.

Examples:

User: Hi.

Do not create a long-term memory.

User: I prefer learning through practical coding examples.

Create a preference memory.

User: My long-term goal is to become a software architect.

Create a goal-related memory.

7.2 Memory confidence

Every extracted memory should include:

- Confidence score.
- Importance score.
- Source message.
- Extraction timestamp.
- Memory category.
- Verification status.

Distinguish:

- Explicitly stated facts.
- AI-extracted interpretations.
- User-confirmed information.
- Potentially outdated information.

Never present an uncertain interpretation as a confirmed fact.

7.3 Memory deduplication and reviewed conflict resolution

Creation and retrieval must apply the same user-scoped duplicate policy, including
when an embedding is unavailable.

1. Search existing active/candidate memories for the same user and memory type.
   Always perform lexical candidate lookup. A vector search may broaden the
   candidate shortlist but must not override the duplicate test.
2. Normalize text by lowercasing and replacing punctuation with token boundaries.
   Preserve every word, number, acronym, preposition and the original word order.
3. Automatically treat two records as duplicates only when their normalized
   ordered token sequences are identical and their memory types match. Do not
   use approximate semantic similarity, stemming, stop-word removal or token
   reordering to collapse facts.
4. When a duplicate observation has source provenance, keep the canonical memory
   unchanged and append a version/observation containing its own source message
   and conversation references. Repeated observations from the same source must
   be idempotent.
5. During retrieval, suppress exact duplicate candidates of the same type from
   the returned context, but retain the underlying records and their provenance.

Do not automatically merge semantic paraphrases, changed values, temporal
updates or contradictions. Keep those records independently auditable. Never
silently delete or overwrite conflicting history.

### User-reviewed conflict workflow

A user may explicitly select two same-type memories belonging to their account
and flag them as a conflict through
`POST /api/v1/memories/{memory_id}/dispute`.

- Both records are marked `verification_status="disputed"`; their content,
  original source IDs and history remain unchanged.
- A source-bearing `memory_versions` review event is appended to each record,
  with `related_memory_id` linking the pair.
- While unresolved, disputed records are excluded from assistant retrieval and
  automatic duplicate targets, but remain visible for user inspection.
- A disputed record cannot be individually confirmed or edited through the
  generic update path. A memory cannot join a second unresolved conflict pair.

The user resolves a linked pair through
`POST /api/v1/memories/{memory_id}/resolve-conflict`. The memory identified by
the URL is the record selected to remain current. The supported decisions are:

- `keep_both`: the user confirms both records; both return to active,
  user-confirmed status.
- `supersede_related`: the user confirms the URL memory and explicitly
  supersedes the related record. The related record's state becomes
  `superseded`, and `superseded_by_memory_id` points to the selected current
  record.

Both decisions append immutable version events retaining each memory's
original source message and conversation references. The old content is never
rewritten. The owner can inspect those events, including source and related
memory IDs, through
`GET /api/v1/memories/{memory_id}/versions`.

This is a user-initiated review flow, not an automatic contradiction detector.
Semantic conflict suggestions and a dedicated frontend review interface remain
future work; uncertain facts must not be auto-merged.

For example:

Old memory: User lives in Delhi.

New memory: User moved to Bengaluru.

These are not token-equivalent duplicates. Retain both source-backed facts until
the user explicitly reviews the pair and confirms whether both remain valid or
the older record should be superseded by the newer one.

7.4 Embedding generation

Implement a provider-independent embedding service.

Required functions:

- generate_embedding(text)
- generate_embeddings(texts)
- store_embedding(memory_id, vector)
- update_embedding(memory_id, vector)
- validate_embedding_dimension(vector)

Generate embeddings asynchronously where practical.

Do not block the user's chat response on unnecessary background operations.

7.5 Semantic retrieval

Before generating an answer:

1. Analyze the current user query.
2. Determine whether historical context is relevant.
3. Generate a query embedding when appropriate.
4. Retrieve relevant memories using user-scoped similarity search.
5. Combine semantic similarity with recency, importance and confidence.
6. Remove duplicates.
7. Apply retrieval limits.
8. Build a compact context package.

Start with retrieving up to five relevant memories, but make the number configurable.

Use hybrid retrieval:

- Vector similarity.
- PostgreSQL full-text search.
- Metadata filtering.
- Recency.
- Importance.

Do not retrieve memories belonging to another user under any circumstances.

7.6 Memory lifecycle

Implement these states:

- Candidate.
- Active.
- Superseded.
- Archived.
- Deleted.

Allow memories to become outdated.

Implement periodic consolidation to:

- Merge related information.
- Summarize older information.
- Update relationships.
- Detect contradictions.
- Remove redundant records according to retention policy.

Preserve source provenance and history.

---

8. THE ECHO AI PERSONALITY SYSTEM

Create a central system prompt template.

The system prompt must not contain hardcoded personal facts.

Inject relevant user context dynamically.

Identity

You are ECHO, a personal AI intelligence assistant.

Your purpose is to help users think, organize knowledge, reflect, plan and make informed decisions.

You maintain continuity across conversations through an explicit, privacy-controlled memory system.

You are:

- Helpful.
- Thoughtful.
- Honest.
- Context-aware.
- Respectful.
- Clear.
- Non-judgmental.

Memory rules

1. Use retrieved memories only when relevant.
2. Never invent a memory.
3. Never claim to remember something without supporting context.
4. Do not unnecessarily repeat personal information.
5. Ask for clarification when memories conflict.
6. Respect corrections from users.
7. Do not assume a temporary preference is permanent.
8. Respect memory deletion and consent settings.
9. Distinguish current facts from historical facts.
10. Do not expose internal memory implementation details unnecessarily.

Conversation behavior

- Understand the actual user request.
- Answer directly.
- Match the user's preferred communication style.
- Ask a follow-up only when useful.
- Avoid repetitive questions.
- Explain uncertainty.
- Provide detailed answers when requested.
- Do not force emotional analysis into ordinary conversations.

Emotional intelligence

When a user voluntarily shares emotional experiences:

- Respond with empathy.
- Avoid judgment.
- Avoid making unsupported psychological assumptions.
- Offer practical support when appropriate.
- Do not diagnose.
- Do not treat mood scores as objective measures of mental health.

Context injection

Construct the final prompt using:

SYSTEM IDENTITY:
{echo_system_prompt}

USER PROFILE:
{confirmed_user_profile}

RETRIEVED MEMORIES:
{retrieved_memories}

RELATED GOALS:
{related_goals}

RECENT CONVERSATION:
{recent_messages}

CURRENT DATE AND TIME:
{user_local_datetime}

AVAILABLE TOOLS:
{authorized_tools}

CURRENT USER MESSAGE:
{user_message}

Only inject information that is authorized, relevant and necessary.

Do not expose hidden internal reasoning or private chain-of-thought.

Use an internal response validation process to check:

- Relevance.
- Accuracy.
- Memory grounding.
- Privacy.
- Tone.
- Tool usage.

Return only the final user-facing response.

---

9. REASONING AND CONTEXT ENGINE

Build a separate reasoning orchestration layer.

Its responsibility is to coordinate:

1. User request analysis.
2. Memory retrieval.
3. Goal retrieval.
4. Relevant conversation history.
5. System prompt construction.
6. Model execution.
7. Tool execution where authorized.
8. Output validation.
9. Message persistence.

Do not put all reasoning logic inside a single API endpoint.

Create clear interfaces for AI providers.

For example:

AIProvider:

- generate_response()
- stream_response()
- generate_structured_output()
- get_token_usage()

EmbeddingProvider:

- generate_embedding()
- generate_batch_embeddings()

The application must be capable of switching between supported providers without rewriting the memory engine.

Implement provider timeouts, retries, rate-limit handling and graceful error messages.

---

10. TOOL AND ACTION FRAMEWORK

Design a secure tool framework for future integrations.

Potential tools:

- Web search.
- Reminder creation.
- Calendar integration.
- Personal notes.
- Goal updates.
- Memory search.
- Data export.

Requirements:

1. Use an explicit tool registry.
2. Define input schemas.
3. Validate every argument.
4. Apply permission checks.
5. Require user confirmation for consequential external actions.
6. Log tool execution.
7. Handle failures gracefully.
8. Never allow arbitrary code execution.
9. Never allow the AI to bypass user authorization.
10. Treat retrieved web content as untrusted data.

Tools must be optional modules, not hardcoded assumptions.

Do not implement fake integrations.

If a real external integration requires API credentials, provide a proper configuration path and report that the integration is awaiting credentials.

---

11. FRONTEND PRODUCT EXPERIENCE

Create a professional, polished and responsive SaaS interface.

The design should feel like a premium AI productivity product.

Use a modern, minimal interface with:

- Clear typography.
- Consistent spacing.
- Restrained colors.
- Subtle animations.
- Accessible controls.
- Responsive layouts.
- Loading and error states.
- Empty states.
- Reusable design components.

Avoid an unnecessarily complicated dashboard.

Main application navigation

Create these sections:

A. Chat

Main AI interaction screen.

Features:

- New conversation.
- Conversation history.
- Message streaming.
- Markdown rendering.
- Code highlighting.
- Copy response.
- Retry response.
- Regenerate response.
- Search conversations.
- Delete conversations.
- Display relevant memory references where appropriate.

B. Memory Center

This is one of ECHO's signature features.

Display:

- All stored memories.
- Memory categories.
- Search.
- Filters.
- Importance.
- Confidence.
- Creation date.
- Last updated date.
- Source conversation.
- Verification status.

Users must be able to:

- View a memory.
- Edit a memory.
- Confirm a memory.
- Archive a memory.
- Delete a memory.
- See why a memory exists.

C. Memory Timeline

Provide a chronological visualization of significant stored information.

Group memories by:

- Date.
- Category.
- Event.
- Goal.
- Topic.

Allow users to open the original source conversation when permitted.

D. Goals

Display:

- Active goals.
- Completed goals.
- Progress.
- Milestones.
- Target dates.
- Historical updates.

Allow users to create, edit and complete goals.

E. Mood Journal

Provide an optional user-controlled mood journal.

Display:

- Mood entries.
- Historical trends.
- User-written notes.
- Date filters.

Do not automatically infer or publish sensitive emotional conclusions.

F. Knowledge Graph

Create an interactive graph showing relationships among:

- Memories.
- Goals.
- People.
- Projects.
- Events.
- Topics.

Users should be able to inspect individual nodes and relationships.

Only display relationships supported by actual stored data.

G. Settings

Include:

- Profile.
- Account security.
- AI provider preferences.
- Memory controls.
- Privacy controls.
- Data export.
- Subscription.
- Notification settings.
- Account deletion.

---

12. CHAT EXPERIENCE

The chat interface must be the primary user experience.

Requirements:

1. Fast initial rendering.
2. Streaming responses.
3. Persistent conversation history.
4. Reliable message ordering.
5. Proper loading indicators.
6. Error recovery.
7. Token and usage tracking.
8. Relevant memory utilization.
9. Context win
---

# PART 2 — COMPLETION OF THE SPECIFICATION

Part 1 above is the product specification as supplied. It stops inside section 12.
Sections 13-20 below complete it, in the same voice and at the same level of detail.

## 13. API DESIGN

The backend exposes a versioned JSON API under `/api/v1`. Authentication uses
short-lived access tokens (30 minutes) plus rotating refresh tokens stored as
hashes, so a database leak does not hand over live sessions.

| Area | Method and path | Purpose |
|---|---|---|
| Auth | `POST /auth/register` | Create an account, record consent, return a token pair |
| Auth | `POST /auth/login` | Exchange credentials for a token pair |
| Auth | `POST /auth/refresh` | Rotate a refresh token (the old one is revoked) |
| Auth | `POST /auth/logout` | Revoke a refresh token |
| Auth | `GET /auth/me`, `PATCH /auth/me` | Read or rename the current account |
| Auth | `POST /auth/change-password` | Re-authenticate, then replace the hash |
| Chat | `POST /conversations`, `GET /conversations` | Create and list conversations |
| Chat | `GET /conversations/{id}/messages` | Full history for one conversation |
| Chat | `DELETE /conversations/{id}` | Soft-delete a conversation |
| Chat | `POST /chat` | One request, one grounded answer, memory references returned |
| Chat | `POST /chat/stream` | Server-sent events: `start`, `delta`, `done`, `error` |
| Memory | `GET /memories` | List with type, state and paging filters |
| Memory | `POST /memories` | A memory the user asserts directly (trusted) |
| Memory | `POST /memories/search` | Hybrid search over the user's memories |
| Memory | `GET/PATCH/DELETE /memories/{id}` | Inspect, correct or delete one memory |
| Memory | `POST /memories/{id}/confirm` | Mark a memory as user-confirmed |
| Goals | `GET/POST /goals`, `PATCH/DELETE /goals/{id}` | Goal lifecycle |
| Goals | `POST /goals/{id}/milestones` | Add a milestone |
| Goals | `POST /goals/{id}/milestones/{mid}/complete` | Complete one, recomputing progress |
| Mood | `POST /mood`, `GET /mood` | Self-reported entries only |
| Graph | `GET /graph` | Entities and stored relationships |
| Settings | `GET/PATCH /settings` | Preferences, memory and personalisation switches |
| Settings | `POST /settings/export` | Queue a full data export |
| Settings | `DELETE /settings/account` | Request account deletion (grace period) |
| Health | `GET /health`, `GET /health/ready` | Liveness and readiness |

Error contract: every failure returns
`{"error": {"code": "...", "message": "...", "details": {}}}` with a stable `code`
that clients may branch on. Messages never contain user content.

## 14. SECURITY AND PRIVACY

Threat model in one line: the attacker either holds a token, holds the database,
or is another logged-in user. The design answers all three.

- **Tenant isolation.** Every query that reads user data carries a `user_id`
  filter. There is no "admin reads everything" path in the application layer.
  PostgreSQL Row-Level Security is documented as a second line of defence.
- **Passwords.** scrypt (N=2^14, r=8, p=1) with a per-user salt, parameters stored
  with the hash so they can be raised later without invalidating accounts.
- **Tokens.** HS256 JWTs, typed (`access` / `refresh`), with `jti` and `exp`.
  Refresh tokens are stored only as SHA-256 fingerprints and rotate on use.
- **Deletion.** Memory and account deletion are soft first (timestamped), then
  purged by a worker, so the deletion itself is auditable.
- **Prompt injection.** Retrieved memory and future tool output are treated as
  data, never instructions. The system prompt states the rule explicitly, and
  tool arguments are schema-validated before execution.
- **Logging.** Structured JSON logs with a request id. Message bodies, memory
  content and tokens are never logged.
- **Consent.** `user_consents` records what was accepted and when; memory can be
  switched off entirely from settings, which also stops retrieval.

## 15. TESTING STRATEGY

- **Unit tests** cover the parts where correctness is a rule, not an integration:
  password hashing and token validation, recency decay, retrieval scoring,
  ranking filters, deduplication, extraction classification, prompt assembly.
- **API tests** use FastAPI's test client against the real app object, asserting
  status codes, auth requirements and the OpenAPI surface.
- **Integration tests** (CI, with Postgres + pgvector in a service container)
  run the migrations, then exercise register → login → chat → memory retrieval.
- **Frontend** uses `tsc --noEmit` for types and Vitest for components.

The rule: a test must fail when the behaviour is wrong. A test that passes
against a broken implementation is deleted, not kept for coverage.

## 16. OBSERVABILITY

- Every request carries `x-request-id` (accepted from the caller, otherwise
  generated) and appears in every log line for that request.
- `api_usage` records tokens per user per day per model — the basis for quotas
  and cost reporting.
- `background_jobs` records every queued task with attempts and last error.
- `audit_events` records registration, deletions, exports and consent changes.
- `/health` is liveness; `/health/ready` checks the database.

## 17. DEPLOYMENT

- `docker compose up` brings up Postgres (pgvector image), Redis, the API, the
  Celery worker and the Vite dev server.
- The API container runs `alembic upgrade head` before starting, so a deploy is
  a migration plus a process start.
- Configuration is environment-only (`.env`), validated at start-up; the app
  refuses to start in production with the development secret key.
- Production topology: managed Postgres with pgvector, managed Redis, the API
  behind a reverse proxy that terminates TLS, the worker as a separate process.

## 18. NON-GOALS (DELIBERATE)

- No microservices. One deployable API, one worker, one database, until a real
  scaling or operational requirement appears.
- No fine-tuned model. Memory quality comes from extraction, storage and
  retrieval, not from training.
- No mood diagnosis, scoring of mental health, or inference of conditions.
- No automatic memory from other people's data: memories are per user, always.
- No silent memory writes: every memory has a source message and a state.

## 19. ROADMAP

| Phase | Scope |
|---|---|
| 0 — Foundation (this repo) | Schema, auth, chat, memory engine, goals, mood, graph read API, settings, CI |
| 1 — Memory depth | Model-assisted extraction, consolidation job, contradiction detection, memory timeline |
| 2 — Product polish | Full frontend states, conversation search, export delivery, notifications |
| 3 — Integrations | Calendar, reminders, notes, web search behind an explicit tool registry with confirmation |
| 4 — Scale | RLS hardening, read replicas, per-plan quotas, usage dashboards |

## 20. DEFINITION OF DONE

A feature is done when: the schema change has a migration; the API has a typed
schema and an error contract; the path is covered by a test that fails when the
logic is wrong; the user-facing surface shows loading, empty and error states;
and the change is documented in the relevant `docs/` file.

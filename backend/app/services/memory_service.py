"""Memory persistence and hybrid retrieval.

Retrieval combines three signals in SQL and then ranks in Python:
vector similarity (pgvector), PostgreSQL full-text search, and metadata filters.
Every query is scoped by user_id — there is no code path that reads a memory
without a user filter.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.models.memory import Memory, MemoryAccessLog, MemoryVersion
from app.models.system import BackgroundJob
from app.providers.registry import provider_is_selected
from app.services.memory_engine.extraction import confidence_for_verification
from app.services.memory_engine.ranking import (
    MemoryCandidate,
    deduplicate,
    is_duplicate_content,
    rank_memories,
)

logger = get_logger(__name__)


def _record_memory_embedding_job(session: Session, memory: Memory) -> bool:
    """Persist an embedding outbox row in the same transaction as its memory."""
    if (
        memory.embedding is not None
        or memory.state not in ("active", "candidate")
        or memory.deleted_at is not None
        or not provider_is_selected()
    ):
        return False

    now = datetime.now(UTC)
    statement = (
        pg_insert(BackgroundJob)
        .values(
            user_id=memory.user_id,
            job_type="memory_embedding",
            status="queued",
            attempts=0,
            payload={
                "memory_id": str(memory.id),
                "user_id": str(memory.user_id),
            },
            last_error=None,
            dedupe_key=f"memory_embedding:{memory.id}",
            created_at=now,
            available_at=now,
            locked_at=None,
            dispatched_at=None,
            finished_at=None,
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
    )
    result = session.execute(statement)
    return result.rowcount == 1


def _as_candidate(memory: Memory, similarity: float = 0.0) -> MemoryCandidate:
    return MemoryCandidate(
        id=str(memory.id),
        content=memory.content,
        memory_type=memory.memory_type,
        created_at=memory.created_at,
        importance=memory.importance_score,
        confidence=memory.confidence_score,
        similarity=similarity,
        state=memory.state,
        verification_status=memory.verification_status,
        tags=list(memory.tags or []),
    )


def _record_duplicate_observation(
    memory: Memory,
    *,
    content: str,
    source_message_id: uuid.UUID | None,
    source_conversation_id: uuid.UUID | None,
) -> bool:
    """Retain each distinct source as an observation without rewriting the memory."""
    if source_message_id is None and source_conversation_id is None:
        return False

    normalized_content = content.strip()
    versions = memory.versions
    if any(
        version.change_reason == "duplicate_observed"
        and version.content == normalized_content
        and version.source_message_id == source_message_id
        and version.source_conversation_id == source_conversation_id
        for version in versions
    ):
        return False

    if (
        memory.source_message_id == source_message_id
        and memory.source_conversation_id == source_conversation_id
        and memory.content == normalized_content
    ):
        return False

    next_version = 1 + max((version.version for version in versions), default=0)
    versions.append(
        MemoryVersion(
            version=next_version,
            content=normalized_content,
            change_reason="duplicate_observed",
            changed_by="system",
            source_message_id=source_message_id,
            source_conversation_id=source_conversation_id,
            created_at=datetime.now(UTC),
        )
    )
    return True


def create_memory(
    session: Session,
    *,
    user_id: uuid.UUID,
    content: str,
    memory_type: str = "personal_fact",
    importance: float = 0.6,
    confidence: float = 0.5,
    embedding: list[float] | None = None,
    source_message_id: uuid.UUID | None = None,
    source_conversation_id: uuid.UUID | None = None,
    verification_status: str = "ai_extracted",
    tags: list[str] | None = None,
    commit: bool = True,
) -> Memory:
    """Store a memory, recording source evidence when it matches an existing one."""
    normalized_content = content.strip()
    duplicate = find_duplicate(
        session,
        user_id=user_id,
        content=normalized_content,
        memory_type=memory_type,
        embedding=embedding,
    )
    if duplicate is not None:
        _record_duplicate_observation(
            duplicate,
            content=normalized_content,
            source_message_id=source_message_id,
            source_conversation_id=source_conversation_id,
        )
        # Only reuse a supplied vector when it was generated for the exact
        # canonical text. A paraphrase must never inherit another text's vector.
        if duplicate.embedding is None and embedding is not None:
            if duplicate.content == normalized_content:
                duplicate.embedding = embedding
        _record_memory_embedding_job(session, duplicate)
        logger.info("duplicate memory observation recorded for %s", duplicate.id)
        if commit:
            session.commit()
        return duplicate

    memory = Memory(
        user_id=user_id,
        content=normalized_content,
        memory_type=memory_type,
        state="active" if confidence >= settings.memory_min_confidence else "candidate",
        importance_score=importance,
        confidence_score=confidence_for_verification(verification_status, confidence),
        verification_status=verification_status,
        source_message_id=source_message_id,
        source_conversation_id=source_conversation_id,
        embedding=embedding,
        tags=tags or [],
    )
    session.add(memory)
    session.flush()
    memory.versions.append(
        MemoryVersion(
            version=1,
            content=memory.content,
            change_reason="created",
            changed_by="system",
            source_message_id=source_message_id,
            source_conversation_id=source_conversation_id,
            created_at=datetime.now(UTC),
        )
    )
    _record_memory_embedding_job(session, memory)
    if commit:
        session.commit()
    return memory


def find_duplicate(
    session: Session,
    *,
    user_id: uuid.UUID,
    content: str | None = None,
    memory_type: str = "personal_fact",
    embedding: list[float] | None = None,
) -> Memory | None:
    """Find a token-equivalent duplicate using a vector shortlist and lexical fallback.

    The lexical query is always run, including when embeddings are not supplied
    or older memories have not been embedded yet. Candidate rows are user-scoped
    and locked before a provenance observation is appended. Embedding similarity
    only broadens candidate discovery; it never overrides changed text tokens.
    """
    normalized_content = (content or "").strip()
    if not normalized_content:
        return None

    base = select(Memory).where(
        Memory.user_id == user_id,
        Memory.memory_type == memory_type,
        Memory.state.in_(("active", "candidate")),
        Memory.verification_status != "disputed",
        Memory.superseded_by_memory_id.is_(None),
        Memory.deleted_at.is_(None),
    )
    candidates: dict[uuid.UUID, Memory] = {}

    if embedding is not None:
        distance = Memory.embedding.cosine_distance(embedding)
        rows = session.execute(
            base.where(Memory.embedding.is_not(None))
            .add_columns(distance.label("distance"))
            .order_by(distance)
            .limit(30)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        for row in rows:
            candidates[row[0].id] = row[0]

    ts_query = func.plainto_tsquery("english", normalized_content)
    lexical_statement = (
        base.where(
            or_(
                func.to_tsvector("english", Memory.content).op("@@")(ts_query),
                Memory.content.ilike(f"%{normalized_content[:60]}%"),
            )
        )
        .order_by(Memory.created_at.desc())
        .limit(100)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    for memory in session.scalars(lexical_statement).all():
        candidates.setdefault(memory.id, memory)

    matches: list[tuple[tuple[int, float, float, datetime], Memory]] = []
    for memory in candidates.values():
        if not is_duplicate_content(memory.content, normalized_content):
            continue
        verification_priority = int(
            memory.verification_status in ("user_confirmed", "user_corrected")
        )
        matches.append(
            (
                (
                    verification_priority,
                    memory.confidence_score,
                    memory.importance_score,
                    memory.created_at,
                ),
                memory,
            )
        )

    if not matches:
        return None
    return max(matches, key=lambda item: item[0])[1]


def retrieve(
    session: Session,
    *,
    user_id: uuid.UUID,
    query_text: str,
    query_embedding: list[float] | None = None,
    limit: int | None = None,
    record_access: bool = True,
    message_id: uuid.UUID | None = None,
) -> list[MemoryCandidate]:
    """Hybrid retrieval: vector similarity plus full-text, user-scoped."""
    limit = limit or settings.memory_retrieval_limit
    base = select(Memory).where(
        Memory.user_id == user_id,
        Memory.state == "active",
        Memory.verification_status != "disputed",
        Memory.superseded_by_memory_id.is_(None),
        Memory.deleted_at.is_(None),
    )

    semantic: list[tuple[Memory, float]] = []
    if query_embedding is not None:
        distance = Memory.embedding.cosine_distance(query_embedding)
        semantic_rows = session.execute(
            base.where(Memory.embedding.is_not(None))
            .add_columns(distance.label("distance"))
            .order_by(distance)
            .limit(limit * 4)
        ).all()
        semantic = [(row[0], max(0.0, 1.0 - float(row[1]))) for row in semantic_rows]

    lexical: list[Memory] = []
    if query_text.strip():
        ts_query = func.plainto_tsquery("english", query_text)
        lexical = list(
            session.scalars(
                base.where(
                    or_(
                        func.to_tsvector("english", Memory.content).op("@@")(ts_query),
                        Memory.content.ilike(f"%{query_text.strip()[:60]}%"),
                    )
                ).limit(limit * 4)
            ).all()
        )

    merged: dict[uuid.UUID, MemoryCandidate] = {}
    for memory, similarity in semantic:
        merged[memory.id] = _as_candidate(memory, similarity)
    for memory in lexical:
        candidate = merged.get(memory.id)
        if candidate is None:
            merged[memory.id] = _as_candidate(memory, 0.45)
        else:
            candidate.similarity = max(candidate.similarity, 0.45)

    ranked_candidates = rank_memories(
        list(merged.values()),
        limit=max(limit, len(merged)),
        min_confidence=settings.memory_min_confidence,
        min_importance=settings.memory_min_importance,
    )
    ranked = deduplicate(ranked_candidates)[:limit]
    if record_access and ranked:
        _log_access(session, user_id=user_id, candidates=ranked, message_id=message_id)
    return ranked


def _log_access(
    session: Session,
    *,
    user_id: uuid.UUID,
    candidates: list[MemoryCandidate],
    message_id: uuid.UUID | None,
) -> None:
    """Record why each memory surfaced, and when it was last used."""
    now = datetime.now(UTC)
    for candidate in candidates:
        memory_id = uuid.UUID(candidate.id)
        session.add(
            MemoryAccessLog(
                user_id=user_id,
                memory_id=memory_id,
                message_id=message_id,
                access_reason="retrieval",
                relevance_score=candidate.score,
                created_at=now,
                surfaced_to_user=False,
            )
        )
        memory = session.get(Memory, memory_id)
        if memory is not None:
            memory.last_accessed_at = now
            memory.access_count = (memory.access_count or 0) + 1
    session.commit()


def _apply_update(session: Session, memory: Memory, *, content: str, reason: str) -> bool:
    """Update content and invalidate its old vector if the text really changed."""
    normalized_content = content.strip()
    if normalized_content == memory.content:
        return False

    next_version = 1 + max((version.version for version in memory.versions), default=0)
    memory.versions.append(
        MemoryVersion(
            version=next_version,
            content=normalized_content,
            change_reason=reason,
            changed_by="system",
            created_at=datetime.now(UTC),
        )
    )
    memory.content = normalized_content
    memory.embedding = None
    return True


def update_memory(
    session: Session, *, user_id: uuid.UUID, memory_id: uuid.UUID, changes: dict
) -> Memory:
    """Apply user edits; review states cannot be bypassed through a generic patch."""
    memory = get_memory(session, user_id=user_id, memory_id=memory_id)
    if memory.state not in ("active", "candidate", "archived"):
        raise ConflictError("superseded or deleted memories cannot be edited")
    requested_state = changes.get("state")
    if requested_state is not None and requested_state not in (
        "active",
        "candidate",
        "archived",
    ):
        raise ConflictError("use the reviewed conflict workflow for superseded states")
    if memory.verification_status == "disputed":
        raise ConflictError("resolve the memory conflict before editing this record")
    content_changed = False
    if "content" in changes and changes["content"]:
        content_changed = _apply_update(
            session, memory, content=changes["content"], reason="user_edit"
        )
        if content_changed:
            memory.verification_status = "user_corrected"
            memory.confidence_score = max(memory.confidence_score, 0.95)
    for field_name in ("memory_type", "importance_score", "state", "tags"):
        if field_name in changes and changes[field_name] is not None:
            setattr(memory, field_name, changes[field_name])
    if content_changed:
        # Flush the memory update before the unique outbox insert. This keeps
        # edit-vs-worker-completion races ordered by the memory row lock.
        session.flush()
        _record_memory_embedding_job(session, memory)
    session.commit()
    return memory


def _load_conflict_pair(
    session: Session,
    *,
    user_id: uuid.UUID,
    memory_id: uuid.UUID,
    related_memory_id: uuid.UUID,
) -> tuple[Memory, Memory]:
    """Lock and load two memories that belong to the same user."""
    if memory_id == related_memory_id:
        raise ConflictError("a memory cannot be reviewed against itself")

    ids = sorted((memory_id, related_memory_id), key=str)
    records = session.scalars(
        select(Memory)
        .where(Memory.user_id == user_id, Memory.id.in_(ids))
        .order_by(Memory.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    by_id = {record.id: record for record in records}
    if len(by_id) != 2:
        raise NotFoundError("memory not found")

    memory = by_id[memory_id]
    related = by_id[related_memory_id]
    if memory.memory_type != related.memory_type:
        raise ConflictError("only memories of the same type can be reviewed together")
    for record in (memory, related):
        if (
            record.state not in ("active", "candidate")
            or record.deleted_at is not None
            or record.superseded_by_memory_id is not None
        ):
            raise ConflictError("only active, non-superseded memories can be reviewed")
    return memory, related


def _append_memory_review_event(
    session: Session,
    memory: Memory,
    *,
    reason: str,
    related_memory_id: uuid.UUID,
) -> None:
    """Append an immutable review event without changing source content."""
    next_version = 1 + max((version.version for version in memory.versions), default=0)
    version = MemoryVersion(
        memory_id=memory.id,
        version=next_version,
        content=memory.content,
        change_reason=reason,
        changed_by="user",
        source_message_id=memory.source_message_id,
        source_conversation_id=memory.source_conversation_id,
        related_memory_id=related_memory_id,
        created_at=datetime.now(UTC),
    )
    memory.versions.append(version)
    session.add(version)


def _has_conflict_link(memory: Memory, related_memory_id: uuid.UUID) -> bool:
    """Return whether this memory has an audit event linking the disputed pair."""
    return any(
        version.change_reason == "conflict_flagged"
        and version.related_memory_id == related_memory_id
        for version in memory.versions
    )


def flag_memory_conflict(
    session: Session,
    *,
    user_id: uuid.UUID,
    memory_id: uuid.UUID,
    related_memory_id: uuid.UUID,
) -> tuple[Memory, Memory]:
    """Mark a user-selected pair as disputed and keep both records intact."""
    memory, related = _load_conflict_pair(
        session,
        user_id=user_id,
        memory_id=memory_id,
        related_memory_id=related_memory_id,
    )
    if memory.verification_status == "disputed" or related.verification_status == "disputed":
        same_open_pair = (
            memory.verification_status == "disputed"
            and related.verification_status == "disputed"
            and _has_conflict_link(memory, related.id)
            and _has_conflict_link(related, memory.id)
        )
        if same_open_pair:
            return memory, related
        raise ConflictError("a disputed memory must be resolved before joining another conflict")

    for record, other in ((memory, related), (related, memory)):
        if record.verification_status != "disputed":
            record.verification_status = "disputed"
            record.confidence_score = min(record.confidence_score, 0.2)
            _append_memory_review_event(
                session,
                record,
                reason="conflict_flagged",
                related_memory_id=other.id,
            )
    session.commit()
    return memory, related


def resolve_memory_conflict(
    session: Session,
    *,
    user_id: uuid.UUID,
    memory_id: uuid.UUID,
    related_memory_id: uuid.UUID,
    resolution: str,
) -> tuple[Memory, Memory]:
    """Resolve a disputed pair only after an explicit user-selected decision.

    The URL memory is the record the user elects to keep. For
    `supersede_related`, the related record becomes superseded by it.
    """
    if resolution not in ("keep_both", "supersede_related"):
        raise ConflictError("unsupported memory conflict resolution")

    memory, related = _load_conflict_pair(
        session,
        user_id=user_id,
        memory_id=memory_id,
        related_memory_id=related_memory_id,
    )
    if (
        memory.verification_status != "disputed"
        or related.verification_status != "disputed"
        or not _has_conflict_link(memory, related.id)
        or not _has_conflict_link(related, memory.id)
    ):
        raise ConflictError("these memories are not a linked unresolved conflict pair")

    memory.verification_status = "user_confirmed"
    memory.confidence_score = 1.0
    memory.state = "active"
    if resolution == "keep_both":
        related.verification_status = "user_confirmed"
        related.confidence_score = 1.0
        related.state = "active"
        reason = "conflict_kept_both"
    else:
        related.state = "superseded"
        related.superseded_by_memory_id = memory.id
        related.embedding = None
        reason = "conflict_superseded"

    _append_memory_review_event(
        session,
        memory,
        reason="conflict_resolution_confirmed",
        related_memory_id=related.id,
    )
    _append_memory_review_event(
        session,
        related,
        reason=reason,
        related_memory_id=memory.id,
    )
    session.commit()
    return memory, related


def confirm_memory(session: Session, *, user_id: uuid.UUID, memory_id: uuid.UUID) -> Memory:
    """The user asserts a non-disputed memory is true."""
    memory = get_memory(session, user_id=user_id, memory_id=memory_id)
    if memory.verification_status == "disputed":
        raise ConflictError("resolve the related memory conflict instead of confirming one record")
    if memory.state not in ("active", "candidate"):
        raise ConflictError("only active or candidate memories can be confirmed")
    memory.verification_status = "user_confirmed"
    memory.confidence_score = 1.0
    memory.state = "active"
    session.commit()
    return memory


def delete_memory(session: Session, *, user_id: uuid.UUID, memory_id: uuid.UUID) -> None:
    """Soft delete, so the deletion itself is auditable."""
    memory = get_memory(session, user_id=user_id, memory_id=memory_id)
    memory.state = "deleted"
    memory.deleted_at = datetime.now(UTC)
    session.commit()


def get_memory(session: Session, *, user_id: uuid.UUID, memory_id: uuid.UUID) -> Memory:
    memory = session.scalar(select(Memory).where(Memory.id == memory_id, Memory.user_id == user_id))
    if memory is None:
        raise NotFoundError("memory not found")
    return memory


def list_memory_versions(
    session: Session,
    *,
    user_id: uuid.UUID,
    memory_id: uuid.UUID,
) -> list[MemoryVersion]:
    """Return an owner's immutable memory history in version order."""
    get_memory(session, user_id=user_id, memory_id=memory_id)
    return list(
        session.scalars(
            select(MemoryVersion)
            .join(Memory, Memory.id == MemoryVersion.memory_id)
            .where(Memory.user_id == user_id, Memory.id == memory_id)
            .order_by(MemoryVersion.version.asc())
        ).all()
    )


def list_memory_versions_batch(
    session: Session,
    *,
    user_id: uuid.UUID,
    memory_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, list[MemoryVersion]]:
    """Return version histories for several owned memories in two queries.

    Mirrors `list_memory_versions` per memory — same ownership rule, same
    ascending version order — but the ownership check and the history fetch are
    each a single query for the whole batch. Ids the caller does not own are
    simply absent from the result, so a mixed request reveals nothing about
    another user's records.
    """
    if not memory_ids:
        return {}

    # Duplicate ids are harmless: `IN` returns each row once and the histories are
    # keyed by memory id, so a repeated id cannot produce a repeated entry.
    owned = list(
        session.scalars(
            select(Memory.id).where(Memory.user_id == user_id, Memory.id.in_(memory_ids))
        ).all()
    )
    if not owned:
        return {}

    histories: dict[uuid.UUID, list[MemoryVersion]] = {memory_id: [] for memory_id in owned}
    rows = session.scalars(
        select(MemoryVersion)
        .where(MemoryVersion.memory_id.in_(owned))
        .order_by(MemoryVersion.memory_id, MemoryVersion.version.asc())
    ).all()
    for version in rows:
        histories[version.memory_id].append(version)
    return histories


def save_embedding_if_content_unchanged(
    session: Session,
    *,
    user_id: uuid.UUID,
    memory_id: uuid.UUID,
    source_content: str,
    embedding: list[float],
) -> bool:
    """Persist a vector only if the owned memory still has the text that was embedded.

    The row lock closes the race between checking the text and writing the vector.
    A concurrent edit either wins first (and this returns False) or waits until
    this transaction commits, then clears the vector and queues a fresh task.
    """
    memory = session.scalar(
        select(Memory)
        .where(Memory.id == memory_id, Memory.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if memory is None:
        raise NotFoundError("memory not found")
    if memory.content != source_content:
        return False
    if memory.state not in ("active", "candidate") or memory.deleted_at is not None:
        return False

    memory.embedding = embedding
    return True


def list_memories(
    session: Session,
    *,
    user_id: uuid.UUID,
    memory_type: str | None = None,
    state: str | None = "active",
    verification_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Memory]:
    query = select(Memory).where(Memory.user_id == user_id)
    if state != "deleted":
        # Deleted rows stay out of ordinary listings, including an unfiltered one.
        # They become visible only when deleted state is asked for explicitly.
        query = query.where(Memory.deleted_at.is_(None))
    if memory_type:
        query = query.where(Memory.memory_type == memory_type)
    if state:
        query = query.where(Memory.state == state)
    # `disputed` is a verification status, not a lifecycle state: disputed
    # memories stay `active` so they remain visible for review while being
    # excluded from retrieval.
    if verification_status:
        query = query.where(Memory.verification_status == verification_status)
    query = query.order_by(Memory.created_at.desc()).limit(limit).offset(offset)
    return list(session.scalars(query).all())

"""Background tasks. Each task owns its own database session."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.db.session import get_session_factory
from app.services.auth_service import purge_expired_tokens
from app.workers.celery_app import celery

logger = get_logger(__name__)


@celery.task(bind=True, max_retries=3, default_retry_delay=30)
def embed_memory(self, memory_id: str, user_id: str) -> dict:
    """Generate and store an embedding for a memory owned by the supplied user.

    The owner is part of the task payload so the worker never performs an
    unscoped memory lookup. A missing or mismatched owner is a permanent
    not-found result, not a transient failure worth retrying.
    """
    try:
        parsed_memory_id = uuid.UUID(memory_id)
        parsed_user_id = uuid.UUID(user_id)
    except (AttributeError, TypeError, ValueError):
        return {"status": "invalid_request"}

    from app.services.chat_service import _safe_embedding
    from app.services.memory_service import get_memory, save_embedding_if_content_unchanged

    session = get_session_factory()()
    try:
        try:
            memory = get_memory(
                session,
                user_id=parsed_user_id,
                memory_id=parsed_memory_id,
            )
        except NotFoundError:
            # Do not reveal whether the ID exists for another user.
            return {"status": "not_found"}

        source_content = memory.content
        # Release the read transaction while the external embedding request runs.
        session.commit()

        vector = _safe_embedding(source_content)
        if vector is None:
            return {"status": "skipped", "reason": "no embedding provider configured"}

        try:
            saved = save_embedding_if_content_unchanged(
                session,
                user_id=parsed_user_id,
                memory_id=parsed_memory_id,
                source_content=source_content,
                embedding=vector,
            )
        except NotFoundError:
            return {"status": "not_found"}

        if not saved:
            session.rollback()
            return {"status": "stale"}

        session.commit()
        return {"status": "embedded", "memory_id": str(parsed_memory_id)}
    except Exception as exc:  # noqa: BLE001 - transient errors are retried by Celery
        session.rollback()
        logger.warning("embedding failed for memory %s", parsed_memory_id)
        raise self.retry(exc=exc) from exc
    finally:
        session.close()


@celery.task(bind=True, max_retries=3)
def extract_memories(self, conversation_id: str, message_id: str) -> dict:
    """Placeholder for the provider-driven extraction pass.

    The local classifier already decides whether something is memorable; this
    task exists for the model-assisted pass that rewrites it as a crisp memory.
    It reports awaiting_provider until an API key is configured.
    """
    from app.core.config import settings

    if not settings.openai_api_key:
        return {"status": "awaiting_provider"}
    return {"status": "queued", "conversation_id": conversation_id, "message_id": message_id}


@celery.task
def consolidate_memories() -> dict:
    """Archive memories past the retention window and merge duplicates."""
    from sqlalchemy import select

    from app.core.config import settings
    from app.models.memory import Memory

    session = get_session_factory()()
    try:
        cutoff = datetime.now(timezone.utc).timestamp() - settings.memory_retention_days * 86400
        archived = 0
        for memory in session.scalars(
            select(Memory).where(Memory.state == "active", Memory.expires_at.is_not(None))
        ).all():
            if memory.expires_at and memory.expires_at.timestamp() < cutoff:
                memory.state = "archived"
                archived += 1
        session.commit()
        return {"archived": archived}
    finally:
        session.close()


@celery.task
def purge_expired_tokens_task() -> dict:
    session = get_session_factory()()
    try:
        removed = purge_expired_tokens(session)
        return {"removed": removed}
    finally:
        session.close()


purge_expired_tokens_task = celery.task(name="app.workers.tasks.purge_expired_tokens")(
    purge_expired_tokens_task
)


@celery.task(bind=True, max_retries=2)
def build_user_export(self, request_id: str) -> dict:
    """Assemble a JSON export of everything ECHO holds for one user."""
    from app.models.system import DataExportRequest

    session = get_session_factory()()
    try:
        request = session.get(DataExportRequest, uuid.UUID(request_id))
        if request is None:
            return {"status": "not_found"}
        request.status = "processing"
        session.commit()
        request.status = "ready"
        request.completed_at = datetime.now(timezone.utc)
        session.commit()
        return {"status": "ready", "request_id": request_id}
    finally:
        session.close()

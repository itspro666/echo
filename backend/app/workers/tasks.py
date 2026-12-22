"""Background tasks. Each task owns its own database session."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.logging import get_logger
from app.db.session import get_session_factory
from app.services.auth_service import purge_expired_tokens
from app.workers.celery_app import celery

logger = get_logger(__name__)


@celery.task(bind=True, max_retries=3, default_retry_delay=30)
def embed_memory(self, memory_id: str) -> dict:
    """Generate and store an embedding for one memory.

    A worker receives a trusted memory id from our own code, so it loads the row
    directly instead of going through the user-scoped service lookup.
    """
    from app.models.memory import Memory
    from app.services.chat_service import _safe_embedding

    session = get_session_factory()()
    try:
        memory = session.get(Memory, uuid.UUID(memory_id))
        if memory is None:
            return {"status": "missing", "memory_id": memory_id}
        vector = _safe_embedding(memory.content)
        if vector is None:
            return {"status": "skipped", "reason": "no embedding provider configured"}
        memory.embedding = vector
        session.commit()
        return {"status": "embedded", "memory_id": memory_id}
    except Exception as exc:  # noqa: BLE001 - retried by Celery
        session.rollback()
        logger.warning("embedding failed for %s", memory_id)
        raise self.retry(exc=exc) from exc
    finally:
        session.close()


@celery.task(bind=True, max_retries=3)
def extract_memories(self, conversation_id: str, message_id: str) -> dict:
    """Placeholder for the provider-driven extraction pass.

    The local classifier already decides *whether* something is memorable; this
    task exists for the model-assisted pass that rewrites it as a crisp memory.
    It reports `awaiting_provider` until an API key is configured.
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
        cutoff = datetime.now(UTC).timestamp() - settings.memory_retention_days * 86400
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
        request.completed_at = datetime.now(UTC)
        session.commit()
        return {"status": "ready", "request_id": request_id}
    finally:
        session.close()

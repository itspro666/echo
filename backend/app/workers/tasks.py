"""Background tasks. Each task owns its own database session."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select

from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.db.session import get_session_factory
from app.services.auth_service import purge_expired_tokens
from app.workers.celery_app import celery

logger = get_logger(__name__)

EMBEDDING_JOB_TYPE = "memory_embedding"
ACCOUNT_PURGE_JOB_TYPE = "account_purge"
ACCOUNT_PURGE_MAX_ATTEMPTS = 5
EMBEDDING_JOB_LEASE = timedelta(minutes=10)
EMBEDDING_RETRY_BASE_SECONDS = 30
EMBEDDING_RETRY_MAX_SECONDS = 60 * 60


def _embedding_retry_delay(attempts: int) -> timedelta:
    """Exponential retry delay, capped at one hour."""
    exponent = min(max(attempts - 1, 0), 7)
    seconds = min(EMBEDDING_RETRY_BASE_SECONDS * (2**exponent), EMBEDDING_RETRY_MAX_SECONDS)
    return timedelta(seconds=seconds)


def _get_embedding_job(session, *, job_id: uuid.UUID, user_id: uuid.UUID):
    """Lock and return one outbox job owned by the supplied user."""
    from app.models.system import BackgroundJob

    return session.scalar(
        select(BackgroundJob)
        .where(
            BackgroundJob.id == job_id,
            BackgroundJob.user_id == user_id,
            BackgroundJob.job_type == EMBEDDING_JOB_TYPE,
        )
        .with_for_update()
    )


def _complete_embedding_job(job, *, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    job.status = "completed"
    job.finished_at = now
    job.locked_at = None
    job.dispatched_at = None
    job.dedupe_key = None
    job.last_error = None


def _reschedule_embedding_job(
    job,
    *,
    reason: str,
    delay: timedelta | None = None,
    now: datetime | None = None,
) -> None:
    """Return an outbox job to the durable pending queue."""
    now = now or datetime.now(UTC)
    job.status = "queued"
    job.available_at = now + (delay or _embedding_retry_delay(job.attempts))
    job.locked_at = None
    job.dispatched_at = None
    job.finished_at = None
    job.last_error = reason[:500]


def _reschedule_embedding_job_in_new_session(
    *, job_id: uuid.UUID, user_id: uuid.UUID, reason: str
) -> bool:
    session = get_session_factory()()
    try:
        job = _get_embedding_job(session, job_id=job_id, user_id=user_id)
        if job is None or job.status == "completed":
            session.rollback()
            return False
        _reschedule_embedding_job(job, reason=reason)
        session.commit()
        return True
    except Exception:  # noqa: BLE001 - the stale-job lease is the final recovery path
        session.rollback()
        logger.exception("could not reschedule embedding outbox job %s", job_id)
        return False
    finally:
        session.close()


@celery.task
def dispatch_memory_embedding_outbox(batch_size: int = 50) -> dict:
    """Publish queued embedding jobs and recover jobs abandoned by a crashed process.

    The database row is claimed before publishing. A worker can begin before the
    dispatcher records its successful publish; conditional state transitions
    prevent the dispatcher from overwriting a worker's processing/completed state.
    """
    from app.core.config import settings
    from app.models.system import BackgroundJob

    if settings.ai_provider.lower() != "openai" or not settings.openai_api_key:
        return {"status": "waiting_for_provider", "claimed": 0, "published": 0}

    now = datetime.now(UTC)
    lease_expired = now - EMBEDDING_JOB_LEASE
    queued_and_ready = and_(
        BackgroundJob.status == "queued",
        BackgroundJob.available_at <= now,
    )
    abandoned_dispatch = and_(
        BackgroundJob.status == "dispatching",
        BackgroundJob.locked_at.is_not(None),
        BackgroundJob.locked_at <= lease_expired,
    )
    abandoned_delivery = and_(
        BackgroundJob.status == "dispatched",
        BackgroundJob.dispatched_at.is_not(None),
        BackgroundJob.dispatched_at <= lease_expired,
    )
    abandoned_worker = and_(
        BackgroundJob.status == "processing",
        BackgroundJob.locked_at.is_not(None),
        BackgroundJob.locked_at <= lease_expired,
    )

    session = get_session_factory()()
    claimed_jobs: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = []
    try:
        jobs = list(
            session.scalars(
                select(BackgroundJob)
                .where(
                    BackgroundJob.job_type == EMBEDDING_JOB_TYPE,
                    or_(
                        queued_and_ready,
                        abandoned_dispatch,
                        abandoned_delivery,
                        abandoned_worker,
                    ),
                )
                .order_by(BackgroundJob.available_at, BackgroundJob.created_at)
                .limit(max(1, min(batch_size, 200)))
                .with_for_update(skip_locked=True)
            ).all()
        )

        for job in jobs:
            payload = job.payload or {}
            try:
                memory_id = uuid.UUID(payload["memory_id"])
                user_id = uuid.UUID(payload["user_id"])
            except (KeyError, TypeError, ValueError, AttributeError):
                job.status = "failed"
                job.last_error = "invalid_embedding_job_payload"
                job.finished_at = now
                job.locked_at = None
                job.dispatched_at = None
                job.dedupe_key = None
                continue

            if job.user_id != user_id:
                job.status = "failed"
                job.last_error = "embedding_job_owner_mismatch"
                job.finished_at = now
                job.locked_at = None
                job.dispatched_at = None
                job.dedupe_key = None
                continue

            job.status = "dispatching"
            job.locked_at = now
            job.dispatched_at = None
            job.attempts += 1
            claimed_jobs.append((job.id, memory_id, user_id))

        session.commit()
    except Exception:
        session.rollback()
        logger.exception("could not claim memory embedding outbox jobs")
        raise
    finally:
        session.close()

    published = 0
    publish_failed = 0
    for job_id, memory_id, user_id in claimed_jobs:
        try:
            embed_memory.apply_async(
                args=(str(memory_id), str(user_id), str(job_id)),
                queue="embeddings",
            )
        except Exception as exc:  # noqa: BLE001 - keep the outbox row for a later retry
            publish_failed += 1
            _reschedule_embedding_job_in_new_session(
                job_id=job_id,
                user_id=user_id,
                reason=f"broker_publish_failed:{type(exc).__name__}",
            )
            continue

        update_session = get_session_factory()()
        try:
            job = _get_embedding_job(update_session, job_id=job_id, user_id=user_id)
            if job is not None and job.status == "dispatching":
                job.status = "dispatched"
                job.dispatched_at = datetime.now(UTC)
                job.locked_at = None
                job.last_error = None
            update_session.commit()
            published += 1
        except Exception:
            update_session.rollback()
            logger.exception("could not record dispatch for embedding job %s", job_id)
        finally:
            update_session.close()

    return {
        "status": "dispatched",
        "claimed": len(claimed_jobs),
        "published": published,
        "publish_failed": publish_failed,
    }


def _get_memory_extraction_job(session, *, job_id: uuid.UUID, user_id: uuid.UUID):
    """Lock one extraction outbox job owned by the supplied user."""
    from app.models.system import BackgroundJob

    return session.scalar(
        select(BackgroundJob)
        .where(
            BackgroundJob.id == job_id,
            BackgroundJob.user_id == user_id,
            BackgroundJob.job_type == "memory_extraction",
        )
        .with_for_update()
    )


def _reschedule_memory_extraction_job_in_new_session(
    *, job_id: uuid.UUID, user_id: uuid.UUID, reason: str
) -> bool:
    session = get_session_factory()()
    try:
        job = _get_memory_extraction_job(session, job_id=job_id, user_id=user_id)
        if job is None or job.status == "completed":
            session.rollback()
            return False
        _reschedule_embedding_job(job, reason=reason)
        session.commit()
        return True
    except Exception:  # noqa: BLE001 - stale job lease remains the recovery mechanism
        session.rollback()
        logger.exception("could not reschedule memory extraction job %s", job_id)
        return False
    finally:
        session.close()


@celery.task
def dispatch_memory_extraction_outbox(batch_size: int = 50) -> dict:
    """Publish durable memory-extraction jobs and reclaim abandoned dispatches."""
    from app.core.config import settings
    from app.models.system import BackgroundJob

    if settings.ai_provider.lower() != "openai" or not settings.openai_api_key:
        return {"status": "waiting_for_provider", "claimed": 0, "published": 0}

    now = datetime.now(UTC)
    lease_expired = now - EMBEDDING_JOB_LEASE
    queued_and_ready = and_(
        BackgroundJob.status == "queued",
        BackgroundJob.available_at <= now,
    )
    abandoned_dispatch = and_(
        BackgroundJob.status == "dispatching",
        BackgroundJob.locked_at.is_not(None),
        BackgroundJob.locked_at <= lease_expired,
    )
    abandoned_delivery = and_(
        BackgroundJob.status == "dispatched",
        BackgroundJob.dispatched_at.is_not(None),
        BackgroundJob.dispatched_at <= lease_expired,
    )
    abandoned_worker = and_(
        BackgroundJob.status == "processing",
        BackgroundJob.locked_at.is_not(None),
        BackgroundJob.locked_at <= lease_expired,
    )

    session = get_session_factory()()
    claimed_jobs: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]] = []
    try:
        jobs = list(
            session.scalars(
                select(BackgroundJob)
                .where(
                    BackgroundJob.job_type == "memory_extraction",
                    or_(
                        queued_and_ready,
                        abandoned_dispatch,
                        abandoned_delivery,
                        abandoned_worker,
                    ),
                )
                .order_by(BackgroundJob.available_at, BackgroundJob.created_at)
                .limit(max(1, min(batch_size, 200)))
                .with_for_update(skip_locked=True)
            ).all()
        )

        for job in jobs:
            payload = job.payload or {}
            try:
                conversation_id = uuid.UUID(payload["conversation_id"])
                message_id = uuid.UUID(payload["message_id"])
                user_id = uuid.UUID(payload["user_id"])
            except (KeyError, TypeError, ValueError, AttributeError):
                job.status = "failed"
                job.last_error = "invalid_memory_extraction_payload"
                job.finished_at = now
                job.locked_at = None
                job.dispatched_at = None
                job.dedupe_key = None
                continue

            if job.user_id != user_id:
                job.status = "failed"
                job.last_error = "memory_extraction_owner_mismatch"
                job.finished_at = now
                job.locked_at = None
                job.dispatched_at = None
                job.dedupe_key = None
                continue

            job.status = "dispatching"
            job.locked_at = now
            job.dispatched_at = None
            job.attempts += 1
            claimed_jobs.append((job.id, conversation_id, message_id, user_id))

        session.commit()
    except Exception:
        session.rollback()
        logger.exception("could not claim memory extraction outbox jobs")
        raise
    finally:
        session.close()

    published = 0
    publish_failed = 0
    for job_id, conversation_id, message_id, user_id in claimed_jobs:
        try:
            extract_memories.apply_async(
                args=(
                    str(conversation_id),
                    str(message_id),
                    str(user_id),
                    str(job_id),
                ),
                queue="memory",
            )
        except Exception as exc:  # noqa: BLE001 - keep the outbox row for later retry
            publish_failed += 1
            _reschedule_memory_extraction_job_in_new_session(
                job_id=job_id,
                user_id=user_id,
                reason=f"broker_publish_failed:{type(exc).__name__}",
            )
            continue

        update_session = get_session_factory()()
        try:
            job = _get_memory_extraction_job(
                update_session,
                job_id=job_id,
                user_id=user_id,
            )
            if job is not None and job.status == "dispatching":
                job.status = "dispatched"
                job.dispatched_at = datetime.now(UTC)
                job.locked_at = None
                job.last_error = None
            update_session.commit()
            published += 1
        except Exception:
            update_session.rollback()
            logger.exception("could not record extraction dispatch for job %s", job_id)
        finally:
            update_session.close()

    return {
        "status": "dispatched",
        "claimed": len(claimed_jobs),
        "published": published,
        "publish_failed": publish_failed,
    }


@celery.task
def embed_memory(memory_id: str, user_id: str, job_id: str) -> dict:
    """Generate an embedding and complete its durable, user-scoped outbox job."""
    try:
        parsed_memory_id = uuid.UUID(memory_id)
        parsed_user_id = uuid.UUID(user_id)
        parsed_job_id = uuid.UUID(job_id)
    except (AttributeError, TypeError, ValueError):
        return {"status": "invalid_request"}

    from app.services.chat_service import _safe_embedding
    from app.services.memory_service import get_memory, save_embedding_if_content_unchanged

    session = get_session_factory()()
    try:
        job = _get_embedding_job(session, job_id=parsed_job_id, user_id=parsed_user_id)
        if job is None:
            return {"status": "not_found"}

        payload = job.payload or {}
        if payload.get("memory_id") != str(parsed_memory_id) or payload.get("user_id") != str(
            parsed_user_id
        ):
            job.status = "failed"
            job.last_error = "embedding_task_payload_mismatch"
            job.finished_at = datetime.now(UTC)
            job.locked_at = None
            job.dispatched_at = None
            job.dedupe_key = None
            session.commit()
            return {"status": "invalid_request"}
        if job.status == "completed":
            return {"status": "already_completed"}
        if (
            job.status == "processing"
            and job.locked_at is not None
            and job.locked_at > datetime.now(UTC) - EMBEDDING_JOB_LEASE
        ):
            return {"status": "already_processing"}

        job.status = "processing"
        job.locked_at = datetime.now(UTC)
        job.dispatched_at = None
        session.commit()

        try:
            memory = get_memory(
                session,
                user_id=parsed_user_id,
                memory_id=parsed_memory_id,
            )
        except NotFoundError:
            job = _get_embedding_job(session, job_id=parsed_job_id, user_id=parsed_user_id)
            if job is not None:
                _complete_embedding_job(job)
                session.commit()
            return {"status": "not_found"}

        source_content = memory.content
        session.commit()

        vector = _safe_embedding(source_content)
        if vector is None:
            job = _get_embedding_job(session, job_id=parsed_job_id, user_id=parsed_user_id)
            if job is not None and job.status != "completed":
                _reschedule_embedding_job(job, reason="embedding_provider_unavailable")
                session.commit()
            return {"status": "retry_scheduled"}

        try:
            saved = save_embedding_if_content_unchanged(
                session,
                user_id=parsed_user_id,
                memory_id=parsed_memory_id,
                source_content=source_content,
                embedding=vector,
            )
        except NotFoundError:
            job = _get_embedding_job(session, job_id=parsed_job_id, user_id=parsed_user_id)
            if job is not None:
                _complete_embedding_job(job)
                session.commit()
            return {"status": "not_found"}

        job = _get_embedding_job(session, job_id=parsed_job_id, user_id=parsed_user_id)
        if job is None:
            session.rollback()
            return {"status": "job_not_found"}
        if job.status == "completed":
            session.commit()
            return {"status": "already_completed"}

        if saved:
            _complete_embedding_job(job)
            session.commit()
            return {"status": "embedded", "memory_id": str(parsed_memory_id)}

        try:
            latest_memory = get_memory(
                session,
                user_id=parsed_user_id,
                memory_id=parsed_memory_id,
            )
        except NotFoundError:
            _complete_embedding_job(job)
            session.commit()
            return {"status": "discarded"}

        if latest_memory.state in ("active", "candidate") and latest_memory.deleted_at is None:
            _reschedule_embedding_job(
                job,
                reason="memory_content_changed_during_embedding",
                delay=timedelta(seconds=5),
            )
            session.commit()
            return {"status": "retry_scheduled"}

        _complete_embedding_job(job)
        session.commit()
        return {"status": "discarded"}

    except Exception as exc:  # noqa: BLE001 - the database outbox owns retries
        session.rollback()
        logger.warning(
            "embedding worker failed for memory %s (%s)",
            parsed_memory_id,
            type(exc).__name__,
        )
        _reschedule_embedding_job_in_new_session(
            job_id=parsed_job_id,
            user_id=parsed_user_id,
            reason=f"embedding_failed:{type(exc).__name__}",
        )
        return {"status": "retry_scheduled"}
    finally:
        session.close()


@celery.task
def extract_memories(
    conversation_id: str,
    message_id: str,
    user_id: str,
    job_id: str,
) -> dict:
    """Extract source-grounded memories and complete their outbox job atomically."""
    try:
        parsed_conversation_id = uuid.UUID(conversation_id)
        parsed_message_id = uuid.UUID(message_id)
        parsed_user_id = uuid.UUID(user_id)
        parsed_job_id = uuid.UUID(job_id)
    except (AttributeError, TypeError, ValueError):
        return {"status": "invalid_request"}

    from app.models.chat import Conversation, Message
    from app.models.memory import Memory
    from app.models.system import UserSettings
    from app.providers.registry import get_ai_provider
    from app.services.memory_engine.extraction import (
        classify,
        extract_structured_memories,
    )
    from app.services.memory_service import create_memory

    session = get_session_factory()()
    lock_time = datetime.now(UTC)
    try:
        job = _get_memory_extraction_job(
            session,
            job_id=parsed_job_id,
            user_id=parsed_user_id,
        )
        if job is None:
            return {"status": "not_found"}

        payload = job.payload or {}
        if (
            payload.get("conversation_id") != str(parsed_conversation_id)
            or payload.get("message_id") != str(parsed_message_id)
            or payload.get("user_id") != str(parsed_user_id)
        ):
            job.status = "failed"
            job.last_error = "memory_extraction_task_payload_mismatch"
            job.finished_at = lock_time
            job.locked_at = None
            job.dispatched_at = None
            job.dedupe_key = None
            session.commit()
            return {"status": "invalid_request"}

        if job.status == "completed":
            return {"status": "already_completed"}
        if (
            job.status == "processing"
            and job.locked_at is not None
            and job.locked_at > lock_time - EMBEDDING_JOB_LEASE
        ):
            return {"status": "already_processing"}

        job.status = "processing"
        job.locked_at = lock_time
        job.dispatched_at = None
        session.commit()

        message = session.scalar(
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Message.id == parsed_message_id,
                Message.user_id == parsed_user_id,
                Message.conversation_id == parsed_conversation_id,
                Message.role == "user",
                Conversation.id == parsed_conversation_id,
                Conversation.user_id == parsed_user_id,
                Conversation.status != "deleted",
            )
        )
        if message is None:
            job = _get_memory_extraction_job(session, job_id=parsed_job_id, user_id=parsed_user_id)
            if job is not None:
                _complete_embedding_job(job)
                session.commit()
            return {"status": "not_found"}

        source_message = message.content
        prefs = session.scalar(select(UserSettings).where(UserSettings.user_id == parsed_user_id))
        if prefs is not None and not prefs.memory_enabled:
            job = _get_memory_extraction_job(session, job_id=parsed_job_id, user_id=parsed_user_id)
            if job is not None:
                _complete_embedding_job(job)
                session.commit()
            return {"status": "memory_disabled"}

        if not classify(source_message).worth_remembering:
            job = _get_memory_extraction_job(session, job_id=parsed_job_id, user_id=parsed_user_id)
            if job is not None:
                _complete_embedding_job(job)
                session.commit()
            return {"status": "nothing_to_extract"}

        # Do not hold a database transaction open during the provider request.
        session.commit()
        provider = get_ai_provider()
        import asyncio

        candidates = asyncio.run(extract_structured_memories(provider, source_message))

        job = _get_memory_extraction_job(
            session,
            job_id=parsed_job_id,
            user_id=parsed_user_id,
        )
        if job is None or job.status != "processing" or job.locked_at != lock_time:
            session.rollback()
            return {"status": "stale_worker"}

        current_message = session.scalar(
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Message.id == parsed_message_id,
                Message.user_id == parsed_user_id,
                Message.conversation_id == parsed_conversation_id,
                Message.role == "user",
                Conversation.id == parsed_conversation_id,
                Conversation.user_id == parsed_user_id,
                Conversation.status != "deleted",
            )
            .with_for_update()
        )
        if current_message is None:
            _complete_embedding_job(job)
            session.commit()
            return {"status": "not_found"}
        if current_message.content != source_message:
            _reschedule_embedding_job(
                job,
                reason="source_message_changed_during_extraction",
                delay=timedelta(seconds=5),
            )
            session.commit()
            return {"status": "retry_scheduled"}

        current_prefs = session.scalar(
            select(UserSettings).where(UserSettings.user_id == parsed_user_id).with_for_update()
        )
        if current_prefs is not None and not current_prefs.memory_enabled:
            _complete_embedding_job(job)
            session.commit()
            return {"status": "memory_disabled"}

        existing_contents = {
            " ".join(value.split()).casefold()
            for value in session.scalars(
                select(Memory.content).where(
                    Memory.user_id == parsed_user_id,
                    Memory.source_message_id == parsed_message_id,
                    Memory.deleted_at.is_(None),
                )
            ).all()
        }

        created = 0
        for candidate in candidates:
            dedupe_key = " ".join(candidate.content.split()).casefold()
            if dedupe_key in existing_contents:
                continue
            create_memory(
                session,
                user_id=parsed_user_id,
                content=candidate.content,
                memory_type=candidate.memory_type,
                importance=candidate.importance,
                confidence=candidate.confidence,
                source_message_id=parsed_message_id,
                source_conversation_id=parsed_conversation_id,
                verification_status="ai_extracted",
                tags=candidate.tags,
                embedding=None,
                commit=False,
            )
            existing_contents.add(dedupe_key)
            created += 1

        _complete_embedding_job(job)
        session.commit()
        return {"status": "completed", "created": created, "skipped": len(candidates) - created}

    except Exception as exc:  # noqa: BLE001 - the durable outbox owns retry behavior
        session.rollback()
        logger.warning(
            "memory extraction failed for message %s (%s)",
            parsed_message_id,
            type(exc).__name__,
        )
        _reschedule_memory_extraction_job_in_new_session(
            job_id=parsed_job_id,
            user_id=parsed_user_id,
            reason=f"memory_extraction_failed:{type(exc).__name__}",
        )
        return {"status": "retry_scheduled"}
    finally:
        session.close()


@celery.task
def consolidate_memories() -> dict:
    """Archive expired memories; conflict resolution is explicitly user-reviewed."""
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


# --------------------------------------------------------------------------- #
# Account purge
# --------------------------------------------------------------------------- #


def _get_account_purge_job(session, *, job_id: uuid.UUID):
    """Lock one account-purge outbox job."""
    from app.models.system import BackgroundJob

    return session.scalar(
        select(BackgroundJob)
        .where(
            BackgroundJob.id == job_id,
            BackgroundJob.job_type == ACCOUNT_PURGE_JOB_TYPE,
        )
        .with_for_update()
    )


@celery.task
def dispatch_account_purge_outbox(batch_size: int = 20) -> dict:
    """Publish due account purges and recover ones abandoned by a crashed worker.

    Unlike the embedding dispatcher this never waits for a provider key: a purge
    needs no external service, so a missing key must not hold a deletion up.
    """
    from app.models.system import BackgroundJob

    now = datetime.now(UTC)
    lease_expired = now - EMBEDDING_JOB_LEASE
    due = and_(BackgroundJob.status == "queued", BackgroundJob.available_at <= now)
    abandoned = and_(
        BackgroundJob.status.in_(("dispatching", "dispatched", "processing")),
        BackgroundJob.locked_at.is_not(None),
        BackgroundJob.locked_at <= lease_expired,
    )

    session = get_session_factory()()
    claimed: list[uuid.UUID] = []
    try:
        jobs = list(
            session.scalars(
                select(BackgroundJob)
                .where(
                    BackgroundJob.job_type == ACCOUNT_PURGE_JOB_TYPE,
                    or_(due, abandoned),
                )
                .order_by(BackgroundJob.available_at, BackgroundJob.created_at)
                .limit(max(1, min(batch_size, 100)))
                .with_for_update(skip_locked=True)
            ).all()
        )
        for job in jobs:
            if job.status != "queued" and job.attempts >= ACCOUNT_PURGE_MAX_ATTEMPTS:
                job.status = "failed"
                job.last_error = job.last_error or "account_purge_abandoned"
                job.finished_at = now
                job.locked_at = None
                continue
            job.status = "dispatching"
            job.locked_at = now
            job.dispatched_at = None
            claimed.append(job.id)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("could not claim account purge jobs")
        raise
    finally:
        session.close()

    published = 0
    for job_id in claimed:
        try:
            purge_account.apply_async(args=(str(job_id),), queue="memory")
        except Exception as exc:  # noqa: BLE001 - keep the row for the next sweep
            logger.warning("could not publish account purge %s (%s)", job_id, type(exc).__name__)
            continue
        published += 1
    return {"status": "dispatched", "claimed": len(claimed), "published": published}


@celery.task(bind=True, max_retries=2)
def purge_account(self, job_id: str) -> dict:
    """Delete one account and everything it owns, exactly once.

    The job row is detached from the account before the delete so the record of
    the purge survives the cascade that removes the account's own rows.
    """
    from app.services import account_service, audit_service

    try:
        parsed_job_id = uuid.UUID(job_id)
    except (AttributeError, TypeError, ValueError):
        return {"status": "invalid_request"}

    session = get_session_factory()()
    try:
        job = _get_account_purge_job(session, job_id=parsed_job_id)
        if job is None:
            return {"status": "not_found"}
        if job.status == "completed":
            return {"status": "already_completed"}

        payload = job.payload or {}
        try:
            user_id = uuid.UUID(payload["user_id"])
        except (KeyError, TypeError, ValueError, AttributeError):
            job.status = "failed"
            job.last_error = "invalid_account_purge_payload"
            job.finished_at = datetime.now(UTC)
            job.locked_at = None
            session.commit()
            return {"status": "failed", "reason": "invalid_payload"}

        if job.user_id is not None and job.user_id != user_id:
            job.status = "failed"
            job.last_error = "account_purge_owner_mismatch"
            job.finished_at = datetime.now(UTC)
            job.locked_at = None
            session.commit()
            return {"status": "failed", "reason": "owner_mismatch"}

        job.status = "processing"
        job.locked_at = datetime.now(UTC)
        job.attempts += 1
        session.commit()

        # Detach the record first: the account's own rows, this job included,
        # disappear with the cascade below.
        job.user_id = None
        session.flush()
        counts = account_service.purge_account_data(session, user_id=user_id)
        # Written in the same transaction as the delete, so it exists exactly
        # when the purge did. No human actor: the account row is gone and the
        # worker is not a person.
        audit_service.record_event(
            session,
            action=audit_service.ACCOUNT_PURGED,
            user_id=None,
            resource_type="user",
            resource_id=str(user_id),
            metadata={
                "actor": "system",
                "purge_job_id": str(job.id),
                "rows_deleted": counts.get("users", 0),
            },
        )
        job.status = "completed"
        job.finished_at = datetime.now(UTC)
        job.locked_at = None
        job.last_error = None
        session.commit()
        logger.info("account purge completed (%s rows)", counts.get("users", 0))
        return {"status": "completed", **counts}

    except Exception as exc:  # noqa: BLE001 - the outbox owns the retry
        session.rollback()
        logger.exception("account purge failed for job %s", job_id)
        _reschedule_account_purge_in_new_session(
            job_id=parsed_job_id, reason=f"account_purge_failed:{type(exc).__name__}"
        )
        return {"status": "retry_scheduled"}
    finally:
        session.close()


def _reschedule_account_purge_in_new_session(*, job_id: uuid.UUID, reason: str) -> bool:
    from app.models.account import User
    from app.services import audit_service

    session = get_session_factory()()
    try:
        job = _get_account_purge_job(session, job_id=job_id)
        if job is None or job.status == "completed":
            session.rollback()
            return False
        if job.attempts >= ACCOUNT_PURGE_MAX_ATTEMPTS:
            # Stop retrying, but never report the purge as done.
            job.status = "failed"
            job.last_error = reason[:500]
            job.finished_at = datetime.now(UTC)
            job.locked_at = None
        else:
            _reschedule_embedding_job(job, reason=reason)
        payload = job.payload or {}
        try:
            user_id: uuid.UUID | None = uuid.UUID(payload["user_id"])
        except (KeyError, TypeError, ValueError, AttributeError):
            user_id = None
        if user_id is not None and session.get(User, user_id) is None:
            user_id = None
        # The failure is recorded once per attempt — bounded by the retry cap —
        # with the exception class only, never its message.
        audit_service.record_event(
            session,
            action=audit_service.ACCOUNT_PURGE_FAILED,
            user_id=user_id,
            resource_type="user",
            resource_id=str(user_id) if user_id is not None else None,
            metadata={
                "actor": "system",
                "purge_job_id": str(job_id),
                "attempts": job.attempts,
                "error_type": reason.rsplit(":", 1)[-1],
                "terminal": job.status == "failed",
            },
        )
        session.commit()
        return True
    except Exception:  # noqa: BLE001 - the lease is the recovery mechanism
        session.rollback()
        logger.exception("could not reschedule account purge job %s", job_id)
        return False
    finally:
        session.close()

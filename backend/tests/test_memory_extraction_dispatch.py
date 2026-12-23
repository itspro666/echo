"""Durable dispatch tests for provider-assisted memory extraction."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.core.config import settings
from app.workers import tasks


def make_job():
    now = datetime.now(UTC)
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    user_id = uuid.uuid4()
    return SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        job_type="memory_extraction",
        status="queued",
        attempts=0,
        payload={
            "conversation_id": str(conversation_id),
            "message_id": str(message_id),
            "user_id": str(user_id),
        },
        dedupe_key=f"memory_extraction:{message_id}",
        created_at=now,
        available_at=now - timedelta(seconds=1),
        locked_at=None,
        dispatched_at=None,
        finished_at=None,
        last_error=None,
    )


def test_extraction_dispatcher_waits_for_provider_configuration(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(settings, "ai_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(tasks, "get_session_factory", factory)

    result = tasks.dispatch_memory_extraction_outbox.run()

    assert result == {"status": "waiting_for_provider", "claimed": 0, "published": 0}
    factory.assert_not_called()


def test_extraction_dispatcher_routes_jobs_to_memory_queue(monkeypatch):
    job = make_job()
    claim_session = MagicMock()
    update_session = MagicMock()
    claim_session.scalars.return_value.all.return_value = [job]
    monkeypatch.setattr(settings, "ai_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "configured")
    monkeypatch.setattr(
        tasks,
        "get_session_factory",
        MagicMock(side_effect=[lambda: claim_session, lambda: update_session]),
    )
    monkeypatch.setattr(
        tasks,
        "_get_memory_extraction_job",
        lambda *_args, **_kwargs: job,
    )
    publish = MagicMock()
    monkeypatch.setattr(tasks.extract_memories, "apply_async", publish)

    result = tasks.dispatch_memory_extraction_outbox.run()

    from sqlalchemy.dialects import postgresql

    statement = claim_session.scalars.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert job.attempts == 1
    assert result == {
        "status": "dispatched",
        "claimed": 1,
        "published": 1,
        "publish_failed": 0,
    }
    publish.assert_called_once_with(
        args=(
            job.payload["conversation_id"],
            job.payload["message_id"],
            job.payload["user_id"],
            str(job.id),
        ),
        queue="memory",
    )
    assert job.status == "dispatched"
    assert job.dispatched_at is not None
    claim_session.commit.assert_called_once()
    update_session.commit.assert_called_once()
    claim_session.close.assert_called_once()
    update_session.close.assert_called_once()


def test_extraction_dispatcher_reschedules_failed_broker_publish(monkeypatch):
    job = make_job()
    session = MagicMock()
    session.scalars.return_value.all.return_value = [job]
    rescheduled = []

    def reschedule(*, job_id, user_id, reason):
        rescheduled.append((job_id, user_id, reason))
        return True

    monkeypatch.setattr(settings, "ai_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "configured")
    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(
        tasks,
        "_reschedule_memory_extraction_job_in_new_session",
        reschedule,
    )
    monkeypatch.setattr(
        tasks.extract_memories,
        "apply_async",
        MagicMock(side_effect=RuntimeError("redis unavailable")),
    )

    result = tasks.dispatch_memory_extraction_outbox.run()

    assert result == {
        "status": "dispatched",
        "claimed": 1,
        "published": 0,
        "publish_failed": 1,
    }
    assert rescheduled == [
        (job.id, job.user_id, "broker_publish_failed:RuntimeError")
    ]
    session.commit.assert_called_once()
    session.close.assert_called_once()

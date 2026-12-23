"""Dispatcher behavior for the durable memory-embedding outbox."""

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.core.config import settings
from app.workers import tasks


def make_job():
    now = datetime.now(timezone.utc)
    memory_id = uuid.uuid4()
    user_id = uuid.uuid4()
    return SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        job_type="memory_embedding",
        status="queued",
        attempts=0,
        payload={"memory_id": str(memory_id), "user_id": str(user_id)},
        dedupe_key=f"memory_embedding:{memory_id}",
        created_at=now,
        available_at=now - timedelta(seconds=1),
        locked_at=None,
        dispatched_at=None,
        finished_at=None,
        last_error=None,
    )


def test_dispatcher_leaves_jobs_queued_when_provider_is_unconfigured(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(settings, "ai_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(tasks, "get_session_factory", factory)

    result = tasks.dispatch_memory_embedding_outbox.run()

    assert result == {"status": "waiting_for_provider", "claimed": 0, "published": 0}
    factory.assert_not_called()


def test_dispatcher_claims_jobs_with_skip_locked_and_recovers_broker_failure(monkeypatch):
    job = make_job()
    session = MagicMock()
    session.scalars.return_value.all.return_value = [job]
    rescheduled = []

    def fake_reschedule(*, job_id, user_id, reason):
        rescheduled.append((job_id, user_id, reason))
        job.status = "queued"
        job.last_error = reason
        job.available_at = datetime.now(timezone.utc) + timedelta(seconds=30)
        return True

    publish = MagicMock(side_effect=RuntimeError("redis unavailable"))
    monkeypatch.setattr(settings, "ai_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "test-api-key")
    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_reschedule_embedding_job_in_new_session", fake_reschedule)
    monkeypatch.setattr(tasks.embed_memory, "apply_async", publish)

    result = tasks.dispatch_memory_embedding_outbox.run()

    statement = session.scalars.call_args.args[0]
    from sqlalchemy.dialects import postgresql

    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert job.attempts == 1
    assert result == {
        "status": "dispatched",
        "claimed": 1,
        "published": 0,
        "publish_failed": 1,
    }
    assert job.status == "queued"
    assert job.last_error == "broker_publish_failed:RuntimeError"
    assert rescheduled == [
        (job.id, job.user_id, "broker_publish_failed:RuntimeError")
    ]
    publish.assert_called_once_with(
        args=(
            job.payload["memory_id"],
            job.payload["user_id"],
            str(job.id),
        ),
        queue="embeddings",
    )
    session.commit.assert_called_once()
    session.close.assert_called_once()


def test_dispatcher_marks_published_jobs_and_does_not_overwrite_worker_state(monkeypatch):
    job = make_job()
    claim_session = MagicMock()
    status_session = MagicMock()
    claim_session.scalars.return_value.all.return_value = [job]
    monkeypatch.setattr(settings, "ai_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "test-api-key")
    monkeypatch.setattr(
        tasks,
        "get_session_factory",
        MagicMock(side_effect=[lambda: claim_session, lambda: status_session]),
    )
    monkeypatch.setattr(tasks, "_get_embedding_job", lambda *_args, **_kwargs: job)
    publish = MagicMock()
    monkeypatch.setattr(tasks.embed_memory, "apply_async", publish)

    result = tasks.dispatch_memory_embedding_outbox.run()

    assert result == {
        "status": "dispatched",
        "claimed": 1,
        "published": 1,
        "publish_failed": 0,
    }
    assert job.status == "dispatched"
    assert job.dispatched_at is not None
    assert job.locked_at is None
    publish.assert_called_once()
    claim_session.commit.assert_called_once()
    status_session.commit.assert_called_once()
    claim_session.close.assert_called_once()
    status_session.close.assert_called_once()


def test_embedding_retry_delay_is_exponential_and_capped():
    assert tasks._embedding_retry_delay(1) == timedelta(seconds=30)
    assert tasks._embedding_retry_delay(2) == timedelta(seconds=60)
    assert tasks._embedding_retry_delay(20) == timedelta(hours=1)



def test_reschedule_persists_retry_window_and_preserves_dedupe_key():
    job = make_job()
    job.status = "processing"
    job.attempts = 3
    now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)

    tasks._reschedule_embedding_job(
        job,
        reason="embedding_failed:ProviderError",
        now=now,
    )

    assert job.status == "queued"
    assert job.available_at == now + timedelta(seconds=120)
    assert job.locked_at is None
    assert job.dispatched_at is None
    assert job.finished_at is None
    assert job.dedupe_key.startswith("memory_embedding:")
    assert job.last_error == "embedding_failed:ProviderError"

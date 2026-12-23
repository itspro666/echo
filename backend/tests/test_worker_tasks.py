"""Durable embedding worker ownership, retry, and stale-result tests."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.workers import tasks


def make_job(memory_id: uuid.UUID, user_id: uuid.UUID):
    return SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        job_type="memory_embedding",
        status="dispatched",
        attempts=1,
        payload={"memory_id": str(memory_id), "user_id": str(user_id)},
        dedupe_key=f"memory_embedding:{memory_id}",
        available_at=datetime.now(UTC),
        locked_at=None,
        dispatched_at=datetime.now(UTC),
        finished_at=None,
        last_error=None,
    )


def test_embed_memory_uses_owner_scope_and_completes_outbox_job(monkeypatch):
    memory_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_job(memory_id, user_id)
    memory = SimpleNamespace(content="I prefer practical coding examples", embedding=None)
    session = MagicMock()

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_embedding_job", MagicMock(side_effect=[job, job]))
    monkeypatch.setattr(
        "app.services.memory_service.get_memory",
        lambda _session, *, user_id, memory_id: memory,
    )

    def save_embedding(_session, **kwargs):
        assert kwargs["user_id"] == user_id
        assert kwargs["memory_id"] == memory_id
        assert kwargs["source_content"] == memory.content
        memory.embedding = kwargs["embedding"]
        return True

    monkeypatch.setattr(
        "app.services.memory_service.save_embedding_if_content_unchanged",
        save_embedding,
    )
    monkeypatch.setattr(
        "app.services.chat_service._safe_embedding",
        lambda content: [0.1, 0.2, 0.3],
    )

    result = tasks.embed_memory.run(str(memory_id), str(user_id), str(job.id))

    assert result == {"status": "embedded", "memory_id": str(memory_id)}
    assert memory.embedding == [0.1, 0.2, 0.3]
    assert job.status == "completed"
    assert job.dedupe_key is None
    assert job.finished_at is not None
    assert session.commit.call_count == 3
    session.rollback.assert_not_called()
    session.close.assert_called_once()


def test_embed_memory_rejects_job_not_owned_by_supplied_user(monkeypatch):
    memory_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_job(memory_id, user_id)
    session = MagicMock()
    embedding = MagicMock(return_value=[0.9, 0.8, 0.7])

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_embedding_job", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("app.services.chat_service._safe_embedding", embedding)

    result = tasks.embed_memory.run(str(memory_id), str(uuid.uuid4()), str(job.id))

    assert result == {"status": "not_found"}
    embedding.assert_not_called()
    session.commit.assert_not_called()
    session.close.assert_called_once()


def test_embed_memory_requeues_when_memory_changes_during_provider_call(monkeypatch):
    memory_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_job(memory_id, user_id)
    memory = SimpleNamespace(
        content="old content",
        state="active",
        deleted_at=None,
        embedding=None,
    )
    session = MagicMock()
    reschedule = MagicMock()

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_embedding_job", MagicMock(side_effect=[job, job]))
    monkeypatch.setattr(
        "app.services.memory_service.get_memory",
        lambda _session, *, user_id, memory_id: memory,
    )

    def stale_save(_session, **_kwargs):
        memory.content = "edited content"
        return False

    monkeypatch.setattr(
        "app.services.memory_service.save_embedding_if_content_unchanged",
        stale_save,
    )
    monkeypatch.setattr(
        "app.services.chat_service._safe_embedding",
        lambda _content: [0.1, 0.2, 0.3],
    )
    monkeypatch.setattr(tasks, "_reschedule_embedding_job", reschedule)

    result = tasks.embed_memory.run(str(memory_id), str(user_id), str(job.id))

    assert result == {"status": "retry_scheduled"}
    reschedule.assert_called_once()
    assert reschedule.call_args.kwargs["reason"] == "memory_content_changed_during_embedding"
    assert reschedule.call_args.kwargs["delay"] == timedelta(seconds=5)
    session.commit.assert_called()
    session.close.assert_called_once()


def test_embed_memory_persists_retry_after_provider_failure(monkeypatch):
    memory_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_job(memory_id, user_id)
    memory = SimpleNamespace(content="memory text", embedding=None)
    session = MagicMock()
    reschedule = MagicMock()

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_embedding_job", lambda *_args, **_kwargs: job)
    monkeypatch.setattr(
        "app.services.memory_service.get_memory",
        lambda _session, *, user_id, memory_id: memory,
    )
    monkeypatch.setattr(
        "app.services.chat_service._safe_embedding",
        MagicMock(side_effect=RuntimeError("provider unavailable")),
    )
    monkeypatch.setattr(tasks, "_reschedule_embedding_job_in_new_session", reschedule)

    result = tasks.embed_memory.run(str(memory_id), str(user_id), str(job.id))

    assert result == {"status": "retry_scheduled"}
    reschedule.assert_called_once_with(
        job_id=job.id,
        user_id=user_id,
        reason="embedding_failed:RuntimeError",
    )
    session.rollback.assert_called_once()
    session.close.assert_called_once()


def test_embed_memory_rejects_invalid_ids_without_opening_session(monkeypatch):
    session_factory = MagicMock()
    monkeypatch.setattr(tasks, "get_session_factory", session_factory)

    result = tasks.embed_memory.run("not-a-uuid", str(uuid.uuid4()), str(uuid.uuid4()))

    assert result == {"status": "invalid_request"}
    session_factory.assert_not_called()



def test_embed_memory_ignores_duplicate_delivery_while_active_worker_holds_lease(monkeypatch):
    memory_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_job(memory_id, user_id)
    job.status = "processing"
    job.locked_at = datetime.now(UTC)
    session = MagicMock()
    embedding = MagicMock(return_value=[0.1, 0.2, 0.3])

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_embedding_job", lambda *_args, **_kwargs: job)
    monkeypatch.setattr("app.services.chat_service._safe_embedding", embedding)

    result = tasks.embed_memory.run(str(memory_id), str(user_id), str(job.id))

    assert result == {"status": "already_processing"}
    embedding.assert_not_called()
    session.commit.assert_not_called()
    session.close.assert_called_once()

"""Ownership, consent, provenance, and retry tests for provider memory extraction."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.core.errors import ProviderError
from app.services.memory_engine.extraction import ExtractedMemory
from app.workers import tasks


def make_extraction_job(conversation_id: uuid.UUID, message_id: uuid.UUID, user_id: uuid.UUID):
    return SimpleNamespace(
        id=uuid.uuid4(),
        user_id=user_id,
        job_type="memory_extraction",
        status="dispatched",
        attempts=1,
        payload={
            "conversation_id": str(conversation_id),
            "message_id": str(message_id),
            "user_id": str(user_id),
        },
        dedupe_key=f"memory_extraction:{message_id}",
        available_at=datetime.now(UTC),
        locked_at=None,
        dispatched_at=datetime.now(UTC),
        finished_at=None,
        last_error=None,
    )


def extracted_memory():
    return ExtractedMemory(
        content="The user prefers practical Java examples",
        memory_type="preference",
        importance=0.75,
        confidence=0.82,
        evidence="I prefer practical Java examples",
        tags=["java", "learning"],
    )


def install_worker_mocks(monkeypatch, *, job, message, prefs=None, candidates=None):
    session = MagicMock()
    session.scalar.side_effect = [message, prefs, message, prefs]
    session.scalars.return_value.all.return_value = []
    provider = SimpleNamespace(name="fake-provider")
    create_memory = MagicMock()

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_memory_extraction_job", MagicMock(side_effect=[job, job]))
    monkeypatch.setattr("app.providers.registry.get_ai_provider", lambda: provider)

    async def fake_extract(_provider, _source):
        return candidates if candidates is not None else [extracted_memory()]

    monkeypatch.setattr(
        "app.services.memory_engine.extraction.extract_structured_memories",
        fake_extract,
    )
    monkeypatch.setattr("app.services.memory_service.create_memory", create_memory)
    return session, provider, create_memory


def test_extraction_worker_persists_validated_memories_with_source_provenance(monkeypatch):
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_extraction_job(conversation_id, message_id, user_id)
    source_text = "I prefer practical Java examples because they help me learn."
    message = SimpleNamespace(content=source_text)
    session, _provider, create_memory = install_worker_mocks(
        monkeypatch,
        job=job,
        message=message,
    )

    result = tasks.extract_memories.run(
        str(conversation_id),
        str(message_id),
        str(user_id),
        str(job.id),
    )

    assert result == {"status": "completed", "created": 1, "skipped": 0}
    create_memory.assert_called_once()
    kwargs = create_memory.call_args.kwargs
    assert kwargs["user_id"] == user_id
    assert kwargs["content"] == "The user prefers practical Java examples"
    assert kwargs["memory_type"] == "preference"
    assert kwargs["importance"] == 0.75
    assert kwargs["confidence"] == 0.82
    assert kwargs["source_message_id"] == message_id
    assert kwargs["source_conversation_id"] == conversation_id
    assert kwargs["verification_status"] == "ai_extracted"
    assert kwargs["tags"] == ["java", "learning"]
    assert kwargs["commit"] is False
    assert job.status == "completed"
    assert job.dedupe_key is None
    assert session.commit.call_count == 3
    session.rollback.assert_not_called()
    session.close.assert_called_once()


def test_extraction_worker_honors_user_memory_setting(monkeypatch):
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_extraction_job(conversation_id, message_id, user_id)
    message = SimpleNamespace(content="I prefer practical Java examples.")
    prefs = SimpleNamespace(memory_enabled=False)
    session = MagicMock()
    session.scalar.side_effect = [message, prefs]
    provider = MagicMock()

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_memory_extraction_job", MagicMock(side_effect=[job, job]))
    monkeypatch.setattr("app.providers.registry.get_ai_provider", provider)

    result = tasks.extract_memories.run(
        str(conversation_id),
        str(message_id),
        str(user_id),
        str(job.id),
    )

    assert result == {"status": "memory_disabled"}
    provider.assert_not_called()
    assert job.status == "completed"
    session.commit.assert_called()
    session.close.assert_called_once()


def test_extraction_worker_does_not_read_message_outside_user_conversation(monkeypatch):
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_extraction_job(conversation_id, message_id, user_id)
    session = MagicMock()
    session.scalar.return_value = None
    provider = MagicMock()

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_memory_extraction_job", MagicMock(side_effect=[job, job]))
    monkeypatch.setattr("app.providers.registry.get_ai_provider", provider)

    result = tasks.extract_memories.run(
        str(conversation_id),
        str(message_id),
        str(user_id),
        str(job.id),
    )

    assert result == {"status": "not_found"}
    provider.assert_not_called()
    assert job.status == "completed"
    session.commit.assert_called()
    session.close.assert_called_once()


def test_extraction_worker_retries_provider_failure_without_partial_memories(monkeypatch):
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_extraction_job(conversation_id, message_id, user_id)
    session = MagicMock()
    session.scalar.side_effect = [
        SimpleNamespace(content="I prefer practical Java examples."),
        None,
    ]
    reschedule = MagicMock()
    provider = SimpleNamespace(name="fake-provider")

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_memory_extraction_job", lambda *_args, **_kwargs: job)
    monkeypatch.setattr("app.providers.registry.get_ai_provider", lambda: provider)

    async def fail_extraction(_provider, _source):
        raise ProviderError("provider unavailable")

    monkeypatch.setattr(
        "app.services.memory_engine.extraction.extract_structured_memories",
        fail_extraction,
    )
    monkeypatch.setattr(tasks, "_reschedule_memory_extraction_job_in_new_session", reschedule)

    result = tasks.extract_memories.run(
        str(conversation_id),
        str(message_id),
        str(user_id),
        str(job.id),
    )

    assert result == {"status": "retry_scheduled"}
    reschedule.assert_called_once_with(
        job_id=job.id,
        user_id=user_id,
        reason="memory_extraction_failed:ProviderError",
    )
    session.rollback.assert_called_once()
    session.close.assert_called_once()


def test_extraction_worker_rejects_invalid_identifiers_before_database_access(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(tasks, "get_session_factory", factory)

    result = tasks.extract_memories.run(
        "not-a-uuid",
        str(uuid.uuid4()),
        str(uuid.uuid4()),
        str(uuid.uuid4()),
    )

    assert result == {"status": "invalid_request"}
    factory.assert_not_called()


def test_extraction_worker_requeues_if_source_message_changes_during_provider_call(monkeypatch):
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_extraction_job(conversation_id, message_id, user_id)
    original = "I prefer practical Java examples."
    message_before = SimpleNamespace(content=original)
    message_after = SimpleNamespace(content="I now prefer concise Python examples.")
    session = MagicMock()
    session.scalar.side_effect = [message_before, None, message_after]
    create_memory = MagicMock()
    provider = SimpleNamespace(name="fake-provider")

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_memory_extraction_job", MagicMock(side_effect=[job, job]))
    monkeypatch.setattr("app.providers.registry.get_ai_provider", lambda: provider)

    async def fake_extract(_provider, _source):
        return [extracted_memory()]

    monkeypatch.setattr(
        "app.services.memory_engine.extraction.extract_structured_memories",
        fake_extract,
    )
    monkeypatch.setattr("app.services.memory_service.create_memory", create_memory)

    result = tasks.extract_memories.run(
        str(conversation_id),
        str(message_id),
        str(user_id),
        str(job.id),
    )

    assert result == {"status": "retry_scheduled"}
    assert job.status == "queued"
    assert job.last_error == "source_message_changed_during_extraction"
    assert create_memory.call_count == 0
    session.commit.assert_called()
    session.close.assert_called_once()


def test_extraction_worker_rechecks_memory_setting_after_provider_returns(monkeypatch):
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    user_id = uuid.uuid4()
    job = make_extraction_job(conversation_id, message_id, user_id)
    message = SimpleNamespace(content="I prefer practical Java examples.")
    disabled_prefs = SimpleNamespace(memory_enabled=False)
    session = MagicMock()
    session.scalar.side_effect = [message, None, message, disabled_prefs]
    create_memory = MagicMock()
    provider = SimpleNamespace(name="fake-provider")

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr(tasks, "_get_memory_extraction_job", MagicMock(side_effect=[job, job]))
    monkeypatch.setattr("app.providers.registry.get_ai_provider", lambda: provider)

    async def fake_extract(_provider, _source):
        return [extracted_memory()]

    monkeypatch.setattr(
        "app.services.memory_engine.extraction.extract_structured_memories",
        fake_extract,
    )
    monkeypatch.setattr("app.services.memory_service.create_memory", create_memory)

    result = tasks.extract_memories.run(
        str(conversation_id),
        str(message_id),
        str(user_id),
        str(job.id),
    )

    assert result == {"status": "memory_disabled"}
    assert job.status == "completed"
    create_memory.assert_not_called()
    session.commit.assert_called()
    session.close.assert_called_once()

"""Memory creation, editing, and durable embedding-outbox tests."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.core.errors import NotFoundError
from app.models.memory import Memory, MemoryVersion
from app.services import memory_service


class RecordingSession:
    def __init__(self):
        self.added = []
        self.events = []

    def add(self, row):
        self.added.append(row)

    def flush(self):
        self.events.append("flush")
        for row in self.added:
            if isinstance(row, Memory) and row.id is None:
                row.id = uuid.uuid4()

    def scalars(self, statement):
        return SimpleNamespace(all=lambda: [])

    def execute(self, statement):
        self.events.append("outbox_insert")
        return SimpleNamespace(rowcount=1)

    def commit(self):
        self.events.append("commit")


def make_memory(**overrides):
    values = {
        "id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "content": "I prefer practical examples",
        "embedding": [0.1, 0.2, 0.3],
        "versions": [],
        "verification_status": "ai_extracted",
        "confidence_score": 0.7,
        "memory_type": "preference",
        "importance_score": 0.6,
        "state": "active",
        "deleted_at": None,
        "tags": [],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_create_memory_records_outbox_job_in_same_transaction(monkeypatch):
    session = RecordingSession()
    queue_events = []

    def record_job(current_session, memory):
        assert current_session is session
        assert "commit" not in session.events
        queue_events.append((memory.id, memory.user_id))
        session.events.append("outbox_insert")

    monkeypatch.setattr(memory_service, "_record_memory_embedding_job", record_job)

    memory = memory_service.create_memory(
        session,
        user_id=uuid.uuid4(),
        content="I prefer practical examples when learning",
        embedding=None,
    )

    assert memory.embedding is None
    # Versions are written through the relationship, so they arrive with the
    # memory in the same flush rather than as a separate session.add call.
    assert len(memory.versions) == 1
    assert memory.versions[0].change_reason == "created"
    assert memory.versions[0].content == memory.content
    assert session.events == ["flush", "outbox_insert", "commit"]
    assert queue_events == [(memory.id, memory.user_id)]


def test_content_edit_invalidates_vector_and_records_outbox_atomically(monkeypatch):
    memory = make_memory()
    session = RecordingSession()
    queue_events = []

    def record_job(current_session, updated_memory):
        assert current_session is session
        assert updated_memory.embedding is None
        assert "commit" not in session.events
        queue_events.append((updated_memory.id, updated_memory.user_id))
        session.events.append("outbox_insert")

    monkeypatch.setattr(
        memory_service,
        "get_memory",
        lambda _session, *, user_id, memory_id: memory,
    )
    monkeypatch.setattr(memory_service, "_record_memory_embedding_job", record_job)

    updated = memory_service.update_memory(
        session,
        user_id=memory.user_id,
        memory_id=memory.id,
        changes={"content": "I now prefer concise written explanations"},
    )

    assert updated.content == "I now prefer concise written explanations"
    assert updated.embedding is None
    assert updated.verification_status == "user_corrected"
    assert updated.confidence_score >= 0.95
    version_rows = memory.versions
    assert len(version_rows) == 1
    assert version_rows[0].content == updated.content
    assert version_rows[0].change_reason == "user_edit"
    assert session.events == ["flush", "outbox_insert", "commit"]
    assert queue_events == [(memory.id, memory.user_id)]


def test_same_content_does_not_invalidate_or_create_an_outbox_job(monkeypatch):
    memory = make_memory()
    session = RecordingSession()
    record_job = MagicMock()
    monkeypatch.setattr(
        memory_service,
        "get_memory",
        lambda _session, *, user_id, memory_id: memory,
    )
    monkeypatch.setattr(memory_service, "_record_memory_embedding_job", record_job)

    memory_service.update_memory(
        session,
        user_id=memory.user_id,
        memory_id=memory.id,
        changes={"content": memory.content},
    )

    assert memory.embedding == [0.1, 0.2, 0.3]
    assert not [row for row in session.added if isinstance(row, MemoryVersion)]
    record_job.assert_not_called()
    assert session.events == ["commit"]


def test_outbox_insert_is_idempotent_and_contains_owner_and_memory_ids(monkeypatch):
    session = MagicMock()
    session.execute.return_value.rowcount = 1
    memory = make_memory(embedding=None)
    monkeypatch.setattr(memory_service.settings, "ai_provider", "openai")
    monkeypatch.setattr(memory_service.settings, "openai_api_key", "")

    recorded = memory_service._record_memory_embedding_job(session, memory)

    assert recorded is True
    statement = session.execute.call_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    params = compiled.params
    assert "ON CONFLICT (dedupe_key) DO NOTHING" in sql
    assert params["user_id"] == memory.user_id
    assert params["job_type"] == "memory_embedding"
    assert params["status"] == "queued"
    assert params["payload"] == {
        "memory_id": str(memory.id),
        "user_id": str(memory.user_id),
    }
    assert params["dedupe_key"] == f"memory_embedding:{memory.id}"
    assert isinstance(params["available_at"], datetime)
    assert params["available_at"].tzinfo == UTC


def test_duplicate_outbox_key_is_a_safe_noop(monkeypatch):
    session = MagicMock()
    session.execute.return_value.rowcount = 0
    memory = make_memory(embedding=None)
    monkeypatch.setattr(memory_service.settings, "ai_provider", "openai")

    assert memory_service._record_memory_embedding_job(session, memory) is False
    session.execute.assert_called_once()


def test_non_openai_provider_does_not_create_unsupported_job(monkeypatch):
    session = MagicMock()
    memory = make_memory(embedding=None)
    monkeypatch.setattr(memory_service.settings, "ai_provider", "unsupported")

    assert memory_service._record_memory_embedding_job(session, memory) is False
    session.execute.assert_not_called()


def test_embedding_save_uses_owner_scoped_locked_row_and_current_content():
    memory = make_memory(content="latest content", embedding=None)
    session = MagicMock()
    session.scalar.return_value = memory

    saved = memory_service.save_embedding_if_content_unchanged(
        session,
        user_id=memory.user_id,
        memory_id=memory.id,
        source_content="latest content",
        embedding=[0.5, 0.6, 0.7],
    )

    assert saved is True
    assert memory.embedding == [0.5, 0.6, 0.7]
    statement = session.scalar.call_args.args[0]
    assert "FOR UPDATE" in str(statement.compile(dialect=postgresql.dialect()))


def test_embedding_save_rejects_stale_content_and_missing_owner():
    stale_memory = make_memory(content="newer content", embedding=None)
    session = MagicMock()
    session.scalar.return_value = stale_memory

    saved = memory_service.save_embedding_if_content_unchanged(
        session,
        user_id=stale_memory.user_id,
        memory_id=stale_memory.id,
        source_content="older content",
        embedding=[0.5, 0.6, 0.7],
    )

    assert saved is False
    assert stale_memory.embedding is None

    session.scalar.return_value = None
    with pytest.raises(NotFoundError):
        memory_service.save_embedding_if_content_unchanged(
            session,
            user_id=uuid.uuid4(),
            memory_id=uuid.uuid4(),
            source_content="older content",
            embedding=[0.5, 0.6, 0.7],
        )


def test_safe_embedding_uses_a_fresh_event_loop(monkeypatch):
    from app.services import chat_service

    provider = SimpleNamespace(generate_embedding=AsyncMock(return_value=[0.1, 0.2, 0.3]))
    monkeypatch.setattr(chat_service.settings, "openai_api_key", "test-api-key")
    monkeypatch.setattr(chat_service, "get_embedding_provider", lambda: provider)

    result = chat_service._safe_embedding("memory text")

    assert result == [0.1, 0.2, 0.3]
    provider.generate_embedding.assert_awaited_once_with("memory text")


def test_inactive_memories_do_not_create_embedding_jobs(monkeypatch):
    session = MagicMock()
    memory = make_memory(embedding=None, state="archived")
    monkeypatch.setattr(memory_service.settings, "ai_provider", "openai")

    assert memory_service._record_memory_embedding_job(session, memory) is False
    session.execute.assert_not_called()


def test_create_memory_can_join_a_larger_atomic_transaction(monkeypatch):
    session = RecordingSession()
    queue_events = []

    def record_job(current_session, memory):
        queue_events.append((current_session, memory.id, memory.user_id))
        session.events.append("outbox_insert")

    monkeypatch.setattr(memory_service, "_record_memory_embedding_job", record_job)

    memory = memory_service.create_memory(
        session,
        user_id=uuid.uuid4(),
        content="I prefer practical examples when learning",
        embedding=None,
        commit=False,
    )

    assert memory.id is not None
    assert session.events == ["flush", "outbox_insert"]
    assert len(queue_events) == 1
    assert queue_events[0] == (session, memory.id, memory.user_id)

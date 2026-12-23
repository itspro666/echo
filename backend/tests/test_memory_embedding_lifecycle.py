"""Memory creation, editing, and embedding queue lifecycle tests."""

import uuid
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
        for row in self.added:
            if isinstance(row, Memory) and row.id is None:
                row.id = uuid.uuid4()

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


def test_create_memory_commits_before_queueing_embedding(monkeypatch):
    session = RecordingSession()
    queue_events = []

    def queue(memory):
        assert "commit" in session.events
        queue_events.append((memory.id, memory.user_id))

    monkeypatch.setattr(memory_service, "_enqueue_memory_embedding", queue)

    memory = memory_service.create_memory(
        session,
        user_id=uuid.uuid4(),
        content="I prefer practical examples when learning",
        embedding=None,
    )

    assert memory.embedding is None
    assert len([row for row in session.added if isinstance(row, MemoryVersion)]) == 1
    assert session.events == ["commit"]
    assert queue_events == [(memory.id, memory.user_id)]


def test_content_edit_invalidates_old_embedding_and_queues_after_commit(monkeypatch):
    memory = make_memory()
    session = RecordingSession()
    queue_events = []

    def queue(updated_memory):
        queue_events.append((updated_memory.id, updated_memory.user_id))
        session.events.append("enqueue")

    monkeypatch.setattr(
        memory_service,
        "get_memory",
        lambda _session, *, user_id, memory_id: memory,
    )
    monkeypatch.setattr(memory_service, "_enqueue_memory_embedding", queue)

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
    version_rows = [row for row in session.added if isinstance(row, MemoryVersion)]
    assert len(version_rows) == 1
    assert version_rows[0].content == updated.content
    assert session.events == ["commit", "enqueue"]
    assert queue_events == [(memory.id, memory.user_id)]


def test_same_content_does_not_invalidate_or_requeue_embedding(monkeypatch):
    memory = make_memory()
    session = RecordingSession()
    queue = MagicMock()
    monkeypatch.setattr(
        memory_service,
        "get_memory",
        lambda _session, *, user_id, memory_id: memory,
    )
    monkeypatch.setattr(memory_service, "_enqueue_memory_embedding", queue)

    memory_service.update_memory(
        session,
        user_id=memory.user_id,
        memory_id=memory.id,
        changes={"content": memory.content},
    )

    assert memory.embedding == [0.1, 0.2, 0.3]
    assert not [row for row in session.added if isinstance(row, MemoryVersion)]
    queue.assert_not_called()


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


def test_embedding_enqueue_is_skipped_without_configured_provider(monkeypatch):
    monkeypatch.setattr(memory_service.settings, "ai_provider", "openai")
    monkeypatch.setattr(memory_service.settings, "openai_api_key", "")
    memory = make_memory(embedding=None)

    assert memory_service._enqueue_memory_embedding(memory) is False


def test_embedding_enqueue_targets_worker_queue_with_owner_ids(monkeypatch):
    from app.workers.tasks import embed_memory

    monkeypatch.setattr(memory_service.settings, "ai_provider", "openai")
    monkeypatch.setattr(memory_service.settings, "openai_api_key", "test-api-key")
    enqueue = MagicMock()
    monkeypatch.setattr(embed_memory, "apply_async", enqueue)
    memory = make_memory(embedding=None)

    queued = memory_service._enqueue_memory_embedding(memory)

    assert queued is True
    enqueue.assert_called_once_with(
        args=(str(memory.id), str(memory.user_id)),
        queue="embeddings",
    )


def test_embedding_enqueue_failure_does_not_break_committed_memory(monkeypatch):
    from app.workers.tasks import embed_memory

    monkeypatch.setattr(memory_service.settings, "ai_provider", "openai")
    monkeypatch.setattr(memory_service.settings, "openai_api_key", "test-api-key")
    enqueue = MagicMock(side_effect=RuntimeError("broker unavailable"))
    monkeypatch.setattr(embed_memory, "apply_async", enqueue)
    memory = make_memory(embedding=None)

    assert memory_service._enqueue_memory_embedding(memory) is False
    enqueue.assert_called_once()



def test_safe_embedding_uses_a_fresh_event_loop(monkeypatch):
    from app.services import chat_service

    provider = SimpleNamespace(
        generate_embedding=AsyncMock(return_value=[0.1, 0.2, 0.3])
    )
    monkeypatch.setattr(chat_service.settings, "openai_api_key", "test-api-key")
    monkeypatch.setattr(chat_service, "get_embedding_provider", lambda: provider)

    result = chat_service._safe_embedding("memory text")

    assert result == [0.1, 0.2, 0.3]
    provider.generate_embedding.assert_awaited_once_with("memory text")

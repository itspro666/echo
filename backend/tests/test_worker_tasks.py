"""Ownership and stale-result protection for background memory tasks."""

import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.core.errors import NotFoundError
from app.workers import tasks


def test_embed_memory_uses_owner_scope_and_persists_embedding(monkeypatch):
    expected_memory_id = uuid.uuid4()
    expected_user_id = uuid.uuid4()
    memory = SimpleNamespace(content="I prefer practical coding examples", embedding=None)
    session = MagicMock()
    get_memory_calls = []
    save_calls = []

    def scoped_get_memory(_session, *, user_id: uuid.UUID, memory_id: uuid.UUID):
        get_memory_calls.append((user_id, memory_id))
        return memory

    def save_current_embedding(_session, **kwargs):
        save_calls.append(kwargs)
        memory.embedding = kwargs["embedding"]
        return True

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr("app.services.memory_service.get_memory", scoped_get_memory)
    monkeypatch.setattr(
        "app.services.memory_service.save_embedding_if_content_unchanged",
        save_current_embedding,
    )
    monkeypatch.setattr(
        "app.services.chat_service._safe_embedding",
        lambda content: [0.1, 0.2, 0.3],
    )

    result = tasks.embed_memory.run(str(expected_memory_id), str(expected_user_id))

    assert result == {"status": "embedded", "memory_id": str(expected_memory_id)}
    assert get_memory_calls == [(expected_user_id, expected_memory_id)]
    assert save_calls == [
        {
            "user_id": expected_user_id,
            "memory_id": expected_memory_id,
            "source_content": memory.content,
            "embedding": [0.1, 0.2, 0.3],
        }
    ]
    assert memory.embedding == [0.1, 0.2, 0.3]
    assert session.commit.call_count == 2
    session.rollback.assert_not_called()
    session.close.assert_called_once()


def test_embed_memory_does_not_embed_memory_owned_by_another_user(monkeypatch):
    expected_memory_id = uuid.uuid4()
    actual_owner_id = uuid.uuid4()
    supplied_user_id = uuid.uuid4()
    session = MagicMock()
    requested_ids = []

    def scoped_get_memory(_session, *, user_id: uuid.UUID, memory_id: uuid.UUID):
        requested_ids.append((user_id, memory_id))
        if user_id != actual_owner_id or memory_id != expected_memory_id:
            raise NotFoundError("memory not found")
        return SimpleNamespace(content="private memory", embedding=None)

    embedding = MagicMock(return_value=[0.9, 0.8, 0.7])
    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr("app.services.memory_service.get_memory", scoped_get_memory)
    monkeypatch.setattr("app.services.chat_service._safe_embedding", embedding)

    result = tasks.embed_memory.run(str(expected_memory_id), str(supplied_user_id))

    assert result == {"status": "not_found"}
    assert requested_ids == [(supplied_user_id, expected_memory_id)]
    embedding.assert_not_called()
    session.commit.assert_not_called()
    session.rollback.assert_not_called()
    session.close.assert_called_once()


def test_embed_memory_skips_result_when_content_changed_during_embedding(monkeypatch):
    expected_memory_id = uuid.uuid4()
    expected_user_id = uuid.uuid4()
    session = MagicMock()
    save_calls = []

    def scoped_get_memory(_session, *, user_id: uuid.UUID, memory_id: uuid.UUID):
        return SimpleNamespace(content="original memory text", embedding=None)

    def save_current_embedding(_session, **kwargs):
        save_calls.append(kwargs)
        return False

    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: session)
    monkeypatch.setattr("app.services.memory_service.get_memory", scoped_get_memory)
    monkeypatch.setattr(
        "app.services.memory_service.save_embedding_if_content_unchanged",
        save_current_embedding,
    )
    monkeypatch.setattr(
        "app.services.chat_service._safe_embedding",
        lambda content: [0.1, 0.2, 0.3],
    )

    result = tasks.embed_memory.run(str(expected_memory_id), str(expected_user_id))

    assert result == {"status": "stale"}
    assert save_calls[0]["source_content"] == "original memory text"
    session.commit.assert_called_once()
    session.rollback.assert_called_once()
    session.close.assert_called_once()


def test_embed_memory_rejects_invalid_ids_without_opening_session(monkeypatch):
    session_factory = MagicMock()
    monkeypatch.setattr(tasks, "get_session_factory", session_factory)

    result = tasks.embed_memory.run("not-a-uuid", str(uuid.uuid4()))

    assert result == {"status": "invalid_request"}
    session_factory.assert_not_called()

"""Chat turn scheduling and transactional extraction outbox tests."""

import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

from sqlalchemy.dialects import postgresql

from app.services import chat_service


def test_complete_turn_records_extraction_job_with_reply_in_same_transaction(monkeypatch):
    user_id = uuid.uuid4()
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    conversation = SimpleNamespace(id=conversation_id, updated_at=None)
    user_row = SimpleNamespace(
        id=message_id,
        content="I prefer practical Java examples when learning.",
    )
    session = MagicMock()
    session.execute.return_value.rowcount = 1
    monkeypatch.setattr(chat_service, "_settings", lambda *_args: None)

    assistant = chat_service.complete_turn(
        session,
        user_id=user_id,
        conversation=conversation,
        user_row=user_row,
        memories=[],
        messages=[],
        reply_text="That makes sense.",
    )

    assert assistant.role == "assistant"
    assert assistant.content == "That makes sense."
    assert conversation.updated_at is not None
    statement = session.execute.call_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    params = compiled.params
    assert "ON CONFLICT (dedupe_key) DO NOTHING" in str(compiled)
    assert params["job_type"] == "memory_extraction"
    assert params["status"] == "queued"
    assert params["user_id"] == user_id
    assert params["payload"] == {
        "conversation_id": str(conversation_id),
        "message_id": str(message_id),
        "user_id": str(user_id),
    }
    assert params["dedupe_key"] == f"memory_extraction:{message_id}"
    session.commit.assert_called_once()


def test_complete_turn_does_not_queue_extraction_when_memory_is_disabled(monkeypatch):
    user_id = uuid.uuid4()
    conversation = SimpleNamespace(id=uuid.uuid4(), updated_at=None)
    user_row = SimpleNamespace(
        id=uuid.uuid4(),
        content="I prefer practical Java examples when learning.",
    )
    session = MagicMock()
    record_job = MagicMock()
    monkeypatch.setattr(
        chat_service,
        "_settings",
        lambda *_args: SimpleNamespace(memory_enabled=False),
    )
    monkeypatch.setattr(chat_service, "_record_memory_extraction_job", record_job)

    chat_service.complete_turn(
        session,
        user_id=user_id,
        conversation=conversation,
        user_row=user_row,
        memories=[],
        messages=[],
        reply_text="Understood.",
    )

    record_job.assert_not_called()
    session.execute.assert_not_called()
    session.commit.assert_called_once()


def test_complete_turn_does_not_queue_extraction_for_small_talk(monkeypatch):
    session = MagicMock()
    record_job = MagicMock()
    monkeypatch.setattr(chat_service, "_settings", lambda *_args: None)
    monkeypatch.setattr(chat_service, "_record_memory_extraction_job", record_job)

    chat_service.complete_turn(
        session,
        user_id=uuid.uuid4(),
        conversation=SimpleNamespace(id=uuid.uuid4(), updated_at=None),
        user_row=SimpleNamespace(id=uuid.uuid4(), content="hello"),
        memories=[],
        messages=[],
        reply_text="Hello!",
    )

    record_job.assert_not_called()
    session.commit.assert_called_once()


def test_extraction_enqueue_uses_idempotent_unique_dedupe_key():
    session = MagicMock()
    session.execute.return_value.rowcount = 0
    user_id = uuid.uuid4()
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()

    queued = chat_service._record_memory_extraction_job(
        session,
        user_id=user_id,
        conversation_id=conversation_id,
        message_id=message_id,
    )

    assert queued is False
    session.execute.assert_called_once()

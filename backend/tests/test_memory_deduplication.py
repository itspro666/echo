"""Creation-time duplicate matching and source-provenance regression tests."""

import uuid
from datetime import UTC, datetime
from unittest.mock import Mock

from app.models.memory import Memory
from app.services.memory_service import (
    _record_duplicate_observation,
    create_memory,
    find_duplicate,
)


def _memory(*, user_id: uuid.UUID, content: str) -> Memory:
    return Memory(
        id=uuid.uuid4(),
        user_id=user_id,
        content=content,
        memory_type="goal",
        state="active",
        confidence_score=0.8,
        importance_score=0.7,
        created_at=datetime.now(UTC),
        versions=[],
    )


def test_creation_finds_duplicate_without_an_embedding():
    user_id = uuid.uuid4()
    existing = _memory(
        user_id=user_id,
        content="I am learning Python for backend development",
    )
    session = Mock()
    session.scalars.return_value.all.return_value = [existing]

    result = find_duplicate(
        session,
        user_id=user_id,
        content="I am learning Python for backend development.",
        memory_type="goal",
        embedding=None,
    )

    assert result is existing
    statement = str(session.scalars.call_args.args[0])
    assert "memories.user_id" in statement
    assert "memories.memory_type" in statement


def test_creation_does_not_merge_negated_memory():
    user_id = uuid.uuid4()
    existing = _memory(
        user_id=user_id,
        content="I like learning Python for backend development",
    )
    session = Mock()
    session.scalars.return_value.all.return_value = [existing]

    result = find_duplicate(
        session,
        user_id=user_id,
        content="I do not like learning Python for backend development",
        memory_type="goal",
    )

    assert result is None


def test_duplicate_observations_retain_distinct_source_provenance():
    user_id = uuid.uuid4()
    original_message_id = uuid.uuid4()
    original_conversation_id = uuid.uuid4()
    first_new_message_id = uuid.uuid4()
    second_new_message_id = uuid.uuid4()
    memory = _memory(user_id=user_id, content="I am learning Python")
    memory.source_message_id = original_message_id
    memory.source_conversation_id = original_conversation_id

    assert _record_duplicate_observation(
        memory,
        content="I am learning Python",
        source_message_id=first_new_message_id,
        source_conversation_id=original_conversation_id,
    )
    assert _record_duplicate_observation(
        memory,
        content="I am learning Python",
        source_message_id=second_new_message_id,
        source_conversation_id=original_conversation_id,
    )

    assert [version.source_message_id for version in memory.versions] == [
        first_new_message_id,
        second_new_message_id,
    ]
    assert all(
        version.change_reason == "duplicate_observed"
        and version.content == "I am learning Python"
        and version.source_conversation_id == original_conversation_id
        for version in memory.versions
    )


def test_duplicate_observation_is_idempotent_for_same_source():
    user_id = uuid.uuid4()
    message_id = uuid.uuid4()
    conversation_id = uuid.uuid4()
    memory = _memory(user_id=user_id, content="I am learning Python")

    first = _record_duplicate_observation(
        memory,
        content="I am learning Python",
        source_message_id=message_id,
        source_conversation_id=conversation_id,
    )
    second = _record_duplicate_observation(
        memory,
        content="I am learning Python",
        source_message_id=message_id,
        source_conversation_id=conversation_id,
    )

    assert first is True
    assert second is False
    assert len(memory.versions) == 1


def test_new_memory_and_initial_version_keep_source_provenance(monkeypatch):
    from app.services import memory_service

    user_id = uuid.uuid4()
    message_id = uuid.uuid4()
    conversation_id = uuid.uuid4()
    session = Mock()
    session.scalars.return_value.all.return_value = []
    monkeypatch.setattr(memory_service, "_record_memory_embedding_job", lambda *_: False)

    memory = create_memory(
        session,
        user_id=user_id,
        content="I am learning Python",
        memory_type="goal",
        source_message_id=message_id,
        source_conversation_id=conversation_id,
        commit=False,
    )

    assert memory.source_message_id == message_id
    assert memory.source_conversation_id == conversation_id
    assert len(memory.versions) == 1
    assert memory.versions[0].source_message_id == message_id
    assert memory.versions[0].source_conversation_id == conversation_id


def test_retrieval_suppresses_duplicates_but_keeps_conflicts():
    from app.services.memory_service import retrieve

    user_id = uuid.uuid4()
    now = datetime.now(UTC)

    def active_memory(memory_id: uuid.UUID, content: str) -> Memory:
        return Memory(
            id=memory_id,
            user_id=user_id,
            content=content,
            memory_type="preference",
            state="active",
            confidence_score=0.9,
            importance_score=0.8,
            verification_status="user_confirmed",
            created_at=now,
            tags=[],
        )

    duplicate_a = active_memory(
        uuid.uuid4(),
        "I like learning Python for backend development",
    )
    duplicate_b = active_memory(
        uuid.uuid4(),
        "I like learning Python for backend development.",
    )
    contradiction = active_memory(
        uuid.uuid4(),
        "I do not like learning Python for backend development",
    )
    session = Mock()
    session.scalars.return_value.all.return_value = [
        duplicate_a,
        duplicate_b,
        contradiction,
    ]

    results = retrieve(
        session,
        user_id=user_id,
        query_text="Python backend development",
        limit=5,
        record_access=False,
    )

    assert [candidate.id for candidate in results] == [
        str(duplicate_a.id),
        str(contradiction.id),
    ]

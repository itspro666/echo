"""User-reviewed memory conflict and supersession lifecycle tests."""

import uuid
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from app.core.errors import ConflictError, NotFoundError
from app.models.memory import Memory, MemoryVersion
from app.services import memory_service
from app.services.memory_engine.ranking import MemoryCandidate, rank_memories

NOW = datetime(2026, 12, 23, tzinfo=UTC)


def make_memory(
    *,
    user_id: uuid.UUID,
    content: str,
    memory_type: str = "personal_fact",
    verification_status: str = "ai_extracted",
    state: str = "active",
) -> Memory:
    return Memory(
        id=uuid.uuid4(),
        user_id=user_id,
        content=content,
        memory_type=memory_type,
        state=state,
        importance_score=0.8,
        confidence_score=0.8,
        verification_status=verification_status,
        source_message_id=uuid.uuid4(),
        source_conversation_id=uuid.uuid4(),
        created_at=NOW,
        updated_at=NOW,
        versions=[],
        tags=[],
    )


def session_for(*memories: Memory) -> MagicMock:
    session = MagicMock()
    session.scalars.return_value.all.return_value = list(memories)
    return session


def mark_flagged(current: Memory, previous: Memory) -> None:
    """Mirror `flag_memory_conflict`: both disputed and mutually linked.

    Resolution only accepts a pair the user has already flagged, so tests that
    exercise a resolution have to arrive with that review event in place.
    """
    for record, other in ((current, previous), (previous, current)):
        record.verification_status = "disputed"
        record.versions.append(
            MemoryVersion(
                memory_id=record.id,
                version=1,
                content=record.content,
                change_reason="conflict_flagged",
                changed_by="user",
                related_memory_id=other.id,
                created_at=NOW,
            )
        )


def added_versions(session: MagicMock) -> list[MemoryVersion]:
    return [
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], MemoryVersion)
    ]


def test_flag_conflict_marks_both_records_and_preserves_source_content():
    user_id = uuid.uuid4()
    current = make_memory(user_id=user_id, content="I live in Bengaluru")
    previous = make_memory(user_id=user_id, content="I live in Delhi")
    session = session_for(current, previous)

    result = memory_service.flag_memory_conflict(
        session,
        user_id=user_id,
        memory_id=current.id,
        related_memory_id=previous.id,
    )

    assert result == (current, previous)
    assert current.verification_status == "disputed"
    assert previous.verification_status == "disputed"
    assert current.confidence_score == 0.2
    assert previous.confidence_score == 0.2
    assert current.content == "I live in Bengaluru"
    assert previous.content == "I live in Delhi"

    versions = added_versions(session)
    assert len(versions) == 2
    assert {version.change_reason for version in versions} == {"conflict_flagged"}
    assert {version.related_memory_id for version in versions} == {
        current.id,
        previous.id,
    }
    assert all(version.changed_by == "user" for version in versions)
    assert all(version.source_message_id is not None for version in versions)
    assert all(version.source_conversation_id is not None for version in versions)
    session.commit.assert_called_once()


def test_flag_conflict_is_idempotent_when_both_records_are_already_disputed():
    user_id = uuid.uuid4()
    current = make_memory(
        user_id=user_id,
        content="I live in Bengaluru",
        verification_status="disputed",
    )
    previous = make_memory(
        user_id=user_id,
        content="I live in Delhi",
        verification_status="disputed",
    )
    current.versions.append(
        MemoryVersion(
            memory_id=current.id,
            version=1,
            content=current.content,
            change_reason="conflict_flagged",
            changed_by="user",
            related_memory_id=previous.id,
            created_at=NOW,
        )
    )
    previous.versions.append(
        MemoryVersion(
            memory_id=previous.id,
            version=1,
            content=previous.content,
            change_reason="conflict_flagged",
            changed_by="user",
            related_memory_id=current.id,
            created_at=NOW,
        )
    )
    session = session_for(current, previous)

    memory_service.flag_memory_conflict(
        session,
        user_id=user_id,
        memory_id=current.id,
        related_memory_id=previous.id,
    )

    session.add.assert_not_called()
    session.commit.assert_not_called()


def test_conflict_pair_lookup_is_user_scoped_and_locked():
    user_id = uuid.uuid4()
    current = make_memory(user_id=user_id, content="I live in Bengaluru")
    previous = make_memory(user_id=user_id, content="I live in Delhi")
    session = session_for(current, previous)

    memory_service.flag_memory_conflict(
        session,
        user_id=user_id,
        memory_id=current.id,
        related_memory_id=previous.id,
    )

    statement = session.scalars.call_args.args[0]
    sql = str(statement.compile())
    assert "memories.user_id" in sql
    assert "memories.id IN" in sql
    assert "FOR UPDATE" in sql
    assert "ORDER BY memories.id" in sql


def test_conflict_pair_rejects_cross_user_records_without_disclosing_them():
    user_id = uuid.uuid4()
    current = make_memory(user_id=user_id, content="I live in Bengaluru")
    other_users_memory = make_memory(
        user_id=uuid.uuid4(),
        content="I live in Delhi",
    )
    session = session_for(current)

    with pytest.raises(NotFoundError):
        memory_service.flag_memory_conflict(
            session,
            user_id=user_id,
            memory_id=current.id,
            related_memory_id=other_users_memory.id,
        )

    session.commit.assert_not_called()


def test_conflict_pair_rejects_different_memory_types():
    user_id = uuid.uuid4()
    current = make_memory(
        user_id=user_id,
        content="I live in Bengaluru",
        memory_type="personal_fact",
    )
    other = make_memory(
        user_id=user_id,
        content="I prefer Bengaluru",
        memory_type="preference",
    )
    session = session_for(current, other)

    with pytest.raises(ConflictError, match="same type"):
        memory_service.flag_memory_conflict(
            session,
            user_id=user_id,
            memory_id=current.id,
            related_memory_id=other.id,
        )

    session.commit.assert_not_called()


def test_supersession_requires_both_records_to_be_disputed():
    user_id = uuid.uuid4()
    current = make_memory(user_id=user_id, content="I live in Bengaluru")
    previous = make_memory(user_id=user_id, content="I live in Delhi")
    mark_flagged(current, previous)
    # Linked, but only one side is still disputed: the pair is no longer an open
    # conflict, so a second resolution must be refused.
    previous.verification_status = "user_confirmed"
    session = session_for(current, previous)

    with pytest.raises(ConflictError, match="not a linked unresolved conflict pair"):
        memory_service.resolve_memory_conflict(
            session,
            user_id=user_id,
            memory_id=current.id,
            related_memory_id=previous.id,
            resolution="supersede_related",
        )

    session.commit.assert_not_called()


def test_supersede_related_preserves_old_content_and_links_the_replacement():
    user_id = uuid.uuid4()
    current = make_memory(user_id=user_id, content="I currently live in Bengaluru")
    previous = make_memory(user_id=user_id, content="I live in Delhi")
    mark_flagged(current, previous)
    session = session_for(current, previous)

    result = memory_service.resolve_memory_conflict(
        session,
        user_id=user_id,
        memory_id=current.id,
        related_memory_id=previous.id,
        resolution="supersede_related",
    )

    assert result == (current, previous)
    assert current.state == "active"
    assert current.verification_status == "user_confirmed"
    assert current.confidence_score == 1.0
    assert previous.state == "superseded"
    assert previous.verification_status == "disputed"
    assert previous.superseded_by_memory_id == current.id
    assert previous.embedding is None
    assert current.content == "I currently live in Bengaluru"
    assert previous.content == "I live in Delhi"

    versions = added_versions(session)
    assert len(versions) == 2
    by_memory = {version.memory_id: version for version in versions}
    assert by_memory[current.id].change_reason == "conflict_resolution_confirmed"
    assert by_memory[previous.id].change_reason == "conflict_superseded"
    assert by_memory[current.id].related_memory_id == previous.id
    assert by_memory[previous.id].related_memory_id == current.id
    assert by_memory[current.id].content == current.content
    assert by_memory[previous.id].content == previous.content
    assert all(version.changed_by == "user" for version in versions)
    session.commit.assert_called_once()


def test_keep_both_is_an_explicit_user_confirmation():
    user_id = uuid.uuid4()
    first = make_memory(user_id=user_id, content="I work remotely")
    second = make_memory(user_id=user_id, content="I work from the Bengaluru office")
    mark_flagged(first, second)
    session = session_for(first, second)

    memory_service.resolve_memory_conflict(
        session,
        user_id=user_id,
        memory_id=first.id,
        related_memory_id=second.id,
        resolution="keep_both",
    )

    for record in (first, second):
        assert record.state == "active"
        assert record.verification_status == "user_confirmed"
        assert record.confidence_score == 1.0
        assert record.superseded_by_memory_id is None
    assert {version.change_reason for version in added_versions(session)} == {
        "conflict_resolution_confirmed",
        "conflict_kept_both",
    }
    session.commit.assert_called_once()


def test_disputed_memories_are_not_confirmed_individually(monkeypatch):
    user_id = uuid.uuid4()
    memory = make_memory(
        user_id=user_id,
        content="I live in Delhi",
        verification_status="disputed",
    )
    session = MagicMock()
    monkeypatch.setattr(
        memory_service,
        "get_memory",
        lambda *_args, **_kwargs: memory,
    )
    with pytest.raises(ConflictError, match="resolve the related memory conflict"):
        memory_service.confirm_memory(
            session,
            user_id=user_id,
            memory_id=memory.id,
        )

    session.commit.assert_not_called()


def test_disputed_memories_are_excluded_from_retrieval_ranking():
    disputed = MemoryCandidate(
        id="disputed",
        content="I live in Delhi",
        memory_type="personal_fact",
        created_at=NOW,
        importance=0.9,
        confidence=1.0,
        verification_status="disputed",
    )
    confirmed = MemoryCandidate(
        id="confirmed",
        content="I live in Bengaluru",
        memory_type="personal_fact",
        created_at=NOW,
        importance=0.9,
        confidence=1.0,
        verification_status="user_confirmed",
    )

    ranked = rank_memories([disputed, confirmed])

    assert [candidate.id for candidate in ranked] == ["confirmed"]


def test_memory_out_schema_exposes_supersession_link():
    from app.schemas.memory import MemoryOut

    assert "superseded_by_memory_id" in MemoryOut.model_fields


def test_disputed_memory_cannot_join_a_second_conflict_pair():
    user_id = uuid.uuid4()
    disputed = make_memory(
        user_id=user_id,
        content="I live in Bengaluru",
        verification_status="disputed",
    )
    first_pair = make_memory(
        user_id=user_id,
        content="I live in Delhi",
        verification_status="disputed",
    )
    second_pair = make_memory(
        user_id=user_id,
        content="I live in Mysuru",
    )
    disputed.versions.append(
        MemoryVersion(
            memory_id=disputed.id,
            version=1,
            content=disputed.content,
            change_reason="conflict_flagged",
            changed_by="user",
            related_memory_id=first_pair.id,
            created_at=NOW,
        )
    )
    session = session_for(disputed, second_pair)

    with pytest.raises(ConflictError, match="must be resolved"):
        memory_service.flag_memory_conflict(
            session,
            user_id=user_id,
            memory_id=disputed.id,
            related_memory_id=second_pair.id,
        )

    session.commit.assert_not_called()


def test_reviewed_state_cannot_be_set_through_generic_update(monkeypatch):
    user_id = uuid.uuid4()
    memory = make_memory(user_id=user_id, content="I live in Delhi")
    session = MagicMock()
    monkeypatch.setattr(
        memory_service,
        "get_memory",
        lambda *_args, **_kwargs: memory,
    )

    with pytest.raises(ConflictError, match="reviewed conflict workflow"):
        memory_service.update_memory(
            session,
            user_id=user_id,
            memory_id=memory.id,
            changes={"state": "superseded"},
        )

    assert memory.state == "active"
    session.commit.assert_not_called()


def test_disputed_memory_cannot_be_edited_through_generic_update(monkeypatch):
    user_id = uuid.uuid4()
    memory = make_memory(
        user_id=user_id,
        content="I live in Delhi",
        verification_status="disputed",
    )
    session = MagicMock()
    monkeypatch.setattr(
        memory_service,
        "get_memory",
        lambda *_args, **_kwargs: memory,
    )

    with pytest.raises(ConflictError, match="resolve the memory conflict"):
        memory_service.update_memory(
            session,
            user_id=user_id,
            memory_id=memory.id,
            changes={"content": "I now live in Bengaluru"},
        )

    assert memory.content == "I live in Delhi"
    session.commit.assert_not_called()


def test_list_memory_versions_checks_owner_and_orders_history(monkeypatch):
    user_id = uuid.uuid4()
    memory = make_memory(user_id=user_id, content="I live in Bengaluru")
    first = MemoryVersion(
        id=uuid.uuid4(),
        memory_id=memory.id,
        version=1,
        content=memory.content,
        change_reason="created",
        changed_by="system",
        source_message_id=memory.source_message_id,
        source_conversation_id=memory.source_conversation_id,
        created_at=NOW,
    )
    session = MagicMock()
    session.scalars.return_value.all.return_value = [first]
    monkeypatch.setattr(
        memory_service,
        "get_memory",
        lambda _session, *, user_id, memory_id: memory,
    )

    versions = memory_service.list_memory_versions(
        session,
        user_id=user_id,
        memory_id=memory.id,
    )

    assert versions == [first]
    sql = str(session.scalars.call_args.args[0].compile())
    assert "memories.user_id" in sql
    assert "memory_versions.memory_id" in sql
    assert "ORDER BY memory_versions.version" in sql


def test_disputed_memories_are_not_creation_duplicate_candidates():
    user_id = uuid.uuid4()
    session = session_for()
    memory_service.find_duplicate(
        session,
        user_id=user_id,
        content="I live in Bengaluru",
        memory_type="personal_fact",
    )

    sql = str(session.scalars.call_args.args[0].compile())
    assert "memories.verification_status != :verification_status_1" in sql
    assert "memories.superseded_by_memory_id IS NULL" in sql


def test_memory_version_schema_exposes_conflict_and_source_references():
    from app.schemas.memory import MemoryVersionOut

    fields = MemoryVersionOut.model_fields
    assert "source_message_id" in fields
    assert "source_conversation_id" in fields
    assert "related_memory_id" in fields
    assert "change_reason" in fields


def test_disputed_memories_are_listed_by_verification_status_not_state():
    """`disputed` is a verification status; no memory ever has that state."""
    session = MagicMock()
    session.scalars.return_value.all.return_value = []

    memory_service.list_memories(
        session,
        user_id=uuid.uuid4(),
        state="active",
        verification_status="disputed",
    )

    sql = str(session.scalars.call_args.args[0].compile())
    assert "memories.state" in sql
    assert "memories.verification_status" in sql

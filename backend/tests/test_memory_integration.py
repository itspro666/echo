"""Database-backed lifecycle, conflict and isolation tests.

These exercise the real PostgreSQL schema — row locks, JSONB, foreign keys,
vector distance and per-user scoping — which mocks cannot prove. They run when a
database is reachable and are skipped otherwise; CI sets
ECHO_TEST_REQUIRE_DATABASE=1 so a missing database is a failure, not a skip.
"""

import uuid

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError
from app.models.account import User
from app.models.chat import Conversation, Message
from app.models.memory import Memory, MemoryVersion
from app.services import memory_service


@pytest.fixture
def user(db_session) -> User:
    record = User(
        name="Integration User",
        email=f"user-{uuid.uuid4().hex[:12]}@example.com",
        password_hash="scrypt$placeholder",
    )
    db_session.add(record)
    db_session.commit()
    return record


@pytest.fixture
def other_user(db_session) -> User:
    record = User(
        name="Other User",
        email=f"other-{uuid.uuid4().hex[:12]}@example.com",
        password_hash="scrypt$placeholder",
    )
    db_session.add(record)
    db_session.commit()
    return record


def store_memory(session, *, user, content, memory_type="personal_fact", **overrides) -> Memory:
    return memory_service.create_memory(
        session,
        user_id=user.id,
        content=content,
        memory_type=memory_type,
        **overrides,
    )


# --------------------------------------------------------------------------- #
# Lifecycle
# --------------------------------------------------------------------------- #


def test_created_memory_persists_with_provenance_and_first_version(db_session, user):
    conversation = Conversation(user_id=user.id, title="Chat", status="active")
    db_session.add(conversation)
    db_session.commit()
    message = Message(
        conversation_id=conversation.id,
        user_id=user.id,
        role="user",
        content="I am learning Python to become a backend developer",
        metadata_json={},
    )
    db_session.add(message)
    db_session.commit()

    memory = store_memory(
        db_session,
        user=user,
        content="Is learning Python to become a backend developer",
        memory_type="goal",
        importance=0.85,
        confidence=0.8,
        source_message_id=message.id,
        source_conversation_id=conversation.id,
    )

    stored = db_session.get(Memory, memory.id)
    assert stored is not None
    assert stored.user_id == user.id
    assert stored.state == "active"
    assert stored.verification_status == "ai_extracted"
    assert stored.source_message_id == message.id
    assert stored.source_conversation_id == conversation.id

    versions = memory_service.list_memory_versions(db_session, user_id=user.id, memory_id=memory.id)
    assert [(version.version, version.change_reason) for version in versions] == [(1, "created")]
    assert versions[0].source_message_id == message.id


def test_content_edit_appends_a_version_and_invalidates_the_vector(db_session, user):
    memory = store_memory(
        db_session,
        user=user,
        content="Prefers practical examples",
        memory_type="preference",
        embedding=[0.01] * settings.embedding_dimensions,
    )
    assert memory.embedding is not None

    updated = memory_service.update_memory(
        db_session,
        user_id=user.id,
        memory_id=memory.id,
        changes={"content": "Prefers concise written explanations"},
    )

    assert updated.content == "Prefers concise written explanations"
    assert updated.embedding is None
    assert updated.verification_status == "user_corrected"
    assert updated.confidence_score >= 0.95

    versions = memory_service.list_memory_versions(db_session, user_id=user.id, memory_id=memory.id)
    assert [(version.version, version.change_reason) for version in versions] == [
        (1, "created"),
        (2, "user_edit"),
    ]
    assert versions[1].content == "Prefers concise written explanations"


def test_deleted_memory_leaves_ordinary_listings_but_the_owner_can_inspect_it(db_session, user):
    memory = store_memory(db_session, user=user, content="Lives in Delhi")

    memory_service.delete_memory(db_session, user_id=user.id, memory_id=memory.id)

    assert memory_service.list_memories(db_session, user_id=user.id, state="active") == []
    assert memory_service.list_memories(db_session, user_id=user.id, state=None) == []
    # Soft delete keeps the row for its owner: an explicit request for deleted
    # state returns it, and reading it does not restore anything.
    inspected = memory_service.list_memories(db_session, user_id=user.id, state="deleted")
    assert [record.id for record in inspected] == [memory.id]
    assert inspected[0].state == "deleted"

    stored = db_session.get(Memory, memory.id)
    assert stored is not None
    assert stored.state == "deleted"
    assert stored.deleted_at is not None
    # The history survives the delete, which is the point of a soft delete.
    assert memory_service.list_memory_versions(db_session, user_id=user.id, memory_id=memory.id)


# --------------------------------------------------------------------------- #
# Conflict flagging and resolution
# --------------------------------------------------------------------------- #


def flag_pair(session, user, first_content="I live in Bengaluru", second_content="I live in Delhi"):
    current = store_memory(session, user=user, content=first_content)
    previous = store_memory(session, user=user, content=second_content)
    memory_service.flag_memory_conflict(
        session, user_id=user.id, memory_id=current.id, related_memory_id=previous.id
    )
    return current, previous


def test_flagging_marks_both_disputed_and_links_the_pair(db_session, user):
    current, previous = flag_pair(db_session, user)

    for record in (current, previous):
        db_session.refresh(record)
        assert record.verification_status == "disputed"
        assert record.state == "active"
        assert record.confidence_score == pytest.approx(0.2)
    assert current.content == "I live in Bengaluru"
    assert previous.content == "I live in Delhi"

    current_versions = memory_service.list_memory_versions(
        db_session, user_id=user.id, memory_id=current.id
    )
    previous_versions = memory_service.list_memory_versions(
        db_session, user_id=user.id, memory_id=previous.id
    )
    assert [version.change_reason for version in current_versions] == [
        "created",
        "conflict_flagged",
    ]
    assert current_versions[-1].related_memory_id == previous.id
    assert previous_versions[-1].related_memory_id == current.id


def test_disputed_memories_are_listed_by_verification_status(db_session, user):
    current, previous = flag_pair(db_session, user)
    store_memory(db_session, user=user, content="Prefers tea over coffee", memory_type="preference")

    disputed = memory_service.list_memories(
        db_session, user_id=user.id, state="active", verification_status="disputed"
    )

    assert {row.id for row in disputed} == {current.id, previous.id}


def test_keep_both_confirms_both_records_and_keeps_them_retrievable(db_session, user):
    current, previous = flag_pair(db_session, user)

    memory_service.resolve_memory_conflict(
        db_session,
        user_id=user.id,
        memory_id=current.id,
        related_memory_id=previous.id,
        resolution="keep_both",
    )

    for record in (current, previous):
        db_session.refresh(record)
        assert record.verification_status == "user_confirmed"
        assert record.state == "active"
        assert record.confidence_score == pytest.approx(1.0)
        assert record.superseded_by_memory_id is None

    assert (
        memory_service.list_memories(
            db_session, user_id=user.id, state="active", verification_status="disputed"
        )
        == []
    )


def test_supersession_links_the_replacement_and_hides_the_old_record(db_session, user):
    current, previous = flag_pair(db_session, user)

    memory_service.resolve_memory_conflict(
        db_session,
        user_id=user.id,
        memory_id=current.id,
        related_memory_id=previous.id,
        resolution="supersede_related",
    )

    db_session.refresh(current)
    db_session.refresh(previous)
    assert current.state == "active"
    assert current.verification_status == "user_confirmed"
    assert previous.state == "superseded"
    assert previous.superseded_by_memory_id == current.id
    assert previous.content == "I live in Delhi"  # the old statement is preserved

    assert previous.id not in {
        row.id for row in memory_service.list_memories(db_session, user_id=user.id, state="active")
    }
    superseded = memory_service.list_memories(db_session, user_id=user.id, state="superseded")
    assert [row.id for row in superseded] == [previous.id]

    previous_versions = memory_service.list_memory_versions(
        db_session, user_id=user.id, memory_id=previous.id
    )
    assert [version.change_reason for version in previous_versions] == [
        "created",
        "conflict_flagged",
        "conflict_superseded",
    ]
    assert previous_versions[-1].related_memory_id == current.id


def test_resolving_an_unflagged_pair_is_refused(db_session, user):
    first = store_memory(db_session, user=user, content="I live in Bengaluru")
    second = store_memory(db_session, user=user, content="I live in Delhi")

    with pytest.raises(ConflictError):
        memory_service.resolve_memory_conflict(
            db_session,
            user_id=user.id,
            memory_id=first.id,
            related_memory_id=second.id,
            resolution="keep_both",
        )

    db_session.refresh(first)
    assert first.verification_status == "ai_extracted"


# --------------------------------------------------------------------------- #
# Cross-user isolation
# --------------------------------------------------------------------------- #


def test_a_user_cannot_flag_another_users_memory(db_session, user, other_user):
    mine = store_memory(db_session, user=user, content="I live in Bengaluru")
    theirs = store_memory(db_session, user=other_user, content="I live in Delhi")

    with pytest.raises(NotFoundError):
        memory_service.flag_memory_conflict(
            db_session,
            user_id=user.id,
            memory_id=mine.id,
            related_memory_id=theirs.id,
        )

    db_session.refresh(mine)
    db_session.refresh(theirs)
    assert mine.verification_status == "ai_extracted"
    assert theirs.verification_status == "ai_extracted"


def test_a_user_cannot_read_another_users_memory_or_history(db_session, user, other_user):
    theirs = store_memory(db_session, user=other_user, content="I live in Delhi")

    with pytest.raises(NotFoundError):
        memory_service.get_memory(db_session, user_id=user.id, memory_id=theirs.id)
    with pytest.raises(NotFoundError):
        memory_service.list_memory_versions(db_session, user_id=user.id, memory_id=theirs.id)
    with pytest.raises(NotFoundError):
        memory_service.update_memory(
            db_session, user_id=user.id, memory_id=theirs.id, changes={"content": "hijacked"}
        )
    with pytest.raises(NotFoundError):
        memory_service.delete_memory(db_session, user_id=user.id, memory_id=theirs.id)

    db_session.refresh(theirs)
    assert theirs.content == "I live in Delhi"
    assert theirs.state == "active"


def test_retrieval_never_crosses_users(db_session, user, other_user):
    store_memory(db_session, user=user, content="Is learning Python for backend work")
    store_memory(db_session, user=other_user, content="Is learning Python for data work")

    mine = memory_service.retrieve(db_session, user_id=user.id, query_text="learning Python")

    assert mine, "the user's own memory should be retrieved"
    assert all(
        db_session.get(Memory, uuid.UUID(candidate.id)).user_id == user.id for candidate in mine
    )
    assert not any("data work" in candidate.content for candidate in mine)


# --------------------------------------------------------------------------- #
# Retrieval rules
# --------------------------------------------------------------------------- #


def test_disputed_and_superseded_memories_are_not_retrieved(db_session, user):
    disputed_current, disputed_previous = flag_pair(
        db_session, user, "I live in Bengaluru", "I live in Delhi"
    )

    kept = store_memory(db_session, user=user, content="Works remotely from Bengaluru")
    other = store_memory(db_session, user=user, content="Visited Bengaluru last winter")
    memory_service.flag_memory_conflict(
        db_session, user_id=user.id, memory_id=kept.id, related_memory_id=other.id
    )
    memory_service.resolve_memory_conflict(
        db_session,
        user_id=user.id,
        memory_id=kept.id,
        related_memory_id=other.id,
        resolution="supersede_related",
    )

    results = memory_service.retrieve(db_session, user_id=user.id, query_text="Bengaluru")
    returned = {uuid.UUID(candidate.id) for candidate in results}

    assert kept.id in returned
    assert other.id not in returned  # superseded
    assert disputed_current.id not in returned  # still disputed
    assert disputed_previous.id not in returned


def test_retrieval_excludes_disputed_memories_even_at_high_confidence(db_session, user):
    """A disputed memory must not surface, even when its confidence would pass.

    Flagging also drops confidence to 0.2, below the ranking floor, so in normal
    data the exclusion is over-determined and this assertion would hold even if
    the explicit rule disappeared. Building the state directly removes that
    coincidence: the exclusion is enforced twice (in the retrieval query and in
    the ranker), and both have to be gone before this test fails.
    """
    memory = store_memory(db_session, user=user, content="Works from Bengaluru")
    memory.verification_status = "disputed"
    memory.confidence_score = 0.95
    db_session.commit()

    assert memory_service.retrieve(db_session, user_id=user.id, query_text="Bengaluru") == []


def test_retrieval_records_access_for_the_surfacing_user_only(db_session, user, other_user):
    memory = store_memory(db_session, user=user, content="Is learning Python for backend work")
    store_memory(db_session, user=other_user, content="Is learning Python for data work")

    memory_service.retrieve(db_session, user_id=user.id, query_text="learning Python")

    db_session.refresh(memory)
    assert memory.access_count >= 1
    assert memory.last_accessed_at is not None

    other_access_count = db_session.scalar(
        select(func.count())
        .select_from(Memory)
        .where(Memory.user_id == other_user.id, Memory.access_count > 0)
    )
    assert other_access_count == 0


def test_a_stored_embedding_round_trips_through_pgvector(db_session, user):
    dimensions = settings.embedding_dimensions
    vector = [0.0] * (dimensions - 1) + [1.0]
    memory = store_memory(db_session, user=user, content="Vector round trip", embedding=vector)

    db_session.expire_all()
    stored = db_session.get(Memory, memory.id)
    assert stored is not None and stored.embedding is not None
    assert len(stored.embedding) == dimensions
    assert stored.embedding[-1] == pytest.approx(1.0)

    # Distance search must find it for a near-identical query vector.
    results = memory_service.retrieve(
        db_session, user_id=user.id, query_text="", query_embedding=vector
    )
    assert [uuid.UUID(candidate.id) for candidate in results] == [memory.id]


def test_versions_are_immutable_history_not_a_single_mutable_row(db_session, user):
    memory = store_memory(db_session, user=user, content="Prefers practical examples")
    memory_service.update_memory(
        db_session, user_id=user.id, memory_id=memory.id, changes={"content": "Prefers theory"}
    )
    memory_service.update_memory(
        db_session, user_id=user.id, memory_id=memory.id, changes={"content": "Prefers both"}
    )

    versions = memory_service.list_memory_versions(db_session, user_id=user.id, memory_id=memory.id)
    assert [version.version for version in versions] == [1, 2, 3]
    assert [version.content for version in versions] == [
        "Prefers practical examples",
        "Prefers theory",
        "Prefers both",
    ]
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(MemoryVersion)
            .where(MemoryVersion.memory_id == memory.id)
        )
        == 3
    )

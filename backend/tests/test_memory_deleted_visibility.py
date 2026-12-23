"""Soft-deleted memories are inspectable by their owner, and nothing more.

Visibility is not restoration: a deleted memory may be listed when deleted state
is requested explicitly, and must stay invisible and unusable everywhere else.
These tests run against PostgreSQL because the filtering is SQL.
"""

import uuid

import pytest
from sqlalchemy import func, select

from app.core.errors import ConflictError, NotFoundError
from app.models.account import User
from app.models.memory import Memory
from app.services import memory_service


def make_user(session, name: str = "Deleted State") -> User:
    user = User(
        name=name,
        email=f"deleted-{uuid.uuid4().hex[:12]}@example.com",
        password_hash="scrypt$placeholder",
    )
    session.add(user)
    session.commit()
    return user


def store(session, user: User, label: str) -> uuid.UUID:
    memory = memory_service.create_memory(
        session, user_id=user.id, content=f"{label} about the user", memory_type="personal_fact"
    )
    return memory.id


def delete(session, user: User, memory_id: uuid.UUID) -> None:
    memory_service.delete_memory(session, user_id=user.id, memory_id=memory_id)


def ids(memories) -> set[uuid.UUID]:
    return {memory.id for memory in memories}


# --------------------------------------------------------------------------- #
# A. Deleted-memory visibility
# --------------------------------------------------------------------------- #


def test_a_deleted_memory_leaves_the_listing_and_returns_when_deleted_state_is_requested(
    db_session,
):
    user = make_user(db_session)
    memory_id = store(db_session, user, "Lives in Delhi")

    assert ids(memory_service.list_memories(db_session, user_id=user.id)) == {memory_id}

    delete(db_session, user, memory_id)

    assert memory_service.list_memories(db_session, user_id=user.id) == []
    assert ids(memory_service.list_memories(db_session, user_id=user.id, state="deleted")) == {
        memory_id
    }


def test_an_unfiltered_listing_still_excludes_deleted_memories(db_session):
    """`state=None` is the only listing where the deleted-at exclusion is load-bearing."""
    user = make_user(db_session)
    kept = store(db_session, user, "Kept")
    removed = store(db_session, user, "Removed")
    delete(db_session, user, removed)

    listed = memory_service.list_memories(db_session, user_id=user.id, state=None)

    assert ids(listed) == {kept}


def test_inspecting_a_deleted_memory_does_not_reactivate_it(db_session):
    user = make_user(db_session)
    memory_id = store(db_session, user, "Old employer")
    delete(db_session, user, memory_id)

    listed = memory_service.list_memories(db_session, user_id=user.id, state="deleted")

    assert [memory.state for memory in listed] == ["deleted"]
    assert all(memory.deleted_at is not None for memory in listed)
    # Reading the listing must not have changed the stored row.
    stored = db_session.get(Memory, memory_id)
    assert stored is not None
    assert stored.state == "deleted"
    assert stored.deleted_at is not None


# --------------------------------------------------------------------------- #
# B. Lifecycle filtering
# --------------------------------------------------------------------------- #


def test_deleted_state_returns_only_deleted_records(db_session):
    user = make_user(db_session)
    kept = store(db_session, user, "Still here")
    removed = store(db_session, user, "Removed")
    delete(db_session, user, removed)

    assert ids(memory_service.list_memories(db_session, user_id=user.id, state="deleted")) == {
        removed
    }
    assert ids(memory_service.list_memories(db_session, user_id=user.id, state="active")) == {kept}


def test_active_state_never_returns_deleted_records(db_session):
    user = make_user(db_session)
    removed = store(db_session, user, "Removed")
    delete(db_session, user, removed)

    assert memory_service.list_memories(db_session, user_id=user.id, state="active") == []


def test_several_deleted_memories_are_all_returned(db_session):
    user = make_user(db_session)
    removed = [store(db_session, user, f"Gone {index}") for index in range(3)]
    for memory_id in removed:
        delete(db_session, user, memory_id)

    listed = memory_service.list_memories(db_session, user_id=user.id, state="deleted")

    assert ids(listed) == set(removed)


def test_a_mixed_table_is_filtered_on_both_sides(db_session):
    user = make_user(db_session)
    kept = store(db_session, user, "Kept")
    removed = store(db_session, user, "Removed")
    delete(db_session, user, removed)

    assert ids(memory_service.list_memories(db_session, user_id=user.id, state="deleted")) == {
        removed
    }
    assert ids(memory_service.list_memories(db_session, user_id=user.id, state="active")) == {kept}


def test_a_memory_type_filter_still_applies_to_deleted_records(db_session):
    user = make_user(db_session)
    fact = store(db_session, user, "A fact")
    preference = memory_service.create_memory(
        db_session, user_id=user.id, content="Prefers tea", memory_type="preference"
    )
    delete(db_session, user, fact)
    delete(db_session, user, preference.id)

    listed = memory_service.list_memories(
        db_session, user_id=user.id, state="deleted", memory_type="preference"
    )

    assert ids(listed) == {preference.id}


def test_existing_state_filters_are_unchanged(db_session):
    user = make_user(db_session)
    active = store(db_session, user, "Active one")
    candidate = store(db_session, user, "Candidate one")
    memory_service.update_memory(
        db_session, user_id=user.id, memory_id=candidate, changes={"state": "archived"}
    )

    assert ids(memory_service.list_memories(db_session, user_id=user.id, state="archived")) == {
        candidate
    }
    assert ids(memory_service.list_memories(db_session, user_id=user.id, state="active")) == {
        active
    }


def test_disputed_filtering_still_works_and_ignores_deleted_records(db_session):
    user = make_user(db_session)
    first = store(db_session, user, "Lives in Bengaluru")
    second = store(db_session, user, "Lives in Delhi")
    memory_service.flag_memory_conflict(
        db_session, user_id=user.id, memory_id=first, related_memory_id=second
    )
    memory_service.delete_memory(db_session, user_id=user.id, memory_id=second)

    disputed = memory_service.list_memories(
        db_session, user_id=user.id, state="active", verification_status="disputed"
    )

    assert ids(disputed) == {first}


# --------------------------------------------------------------------------- #
# C. Ownership isolation
# --------------------------------------------------------------------------- #


def test_each_user_sees_only_their_own_deleted_memories(db_session):
    first = make_user(db_session, "First")
    second = make_user(db_session, "Second")
    first_memory = store(db_session, first, "First's secret")
    second_memory = store(db_session, second, "Second's secret")
    delete(db_session, first, first_memory)
    delete(db_session, second, second_memory)

    assert ids(memory_service.list_memories(db_session, user_id=first.id, state="deleted")) == {
        first_memory
    }
    assert ids(memory_service.list_memories(db_session, user_id=second.id, state="deleted")) == {
        second_memory
    }


def test_a_user_with_no_deleted_memories_sees_nothing_but_another_users_are_deleted(
    db_session,
):
    first = make_user(db_session, "First")
    second = make_user(db_session, "Second")
    store(db_session, first, "Still active")
    second_memory = store(db_session, second, "Second's secret")
    delete(db_session, second, second_memory)

    assert memory_service.list_memories(db_session, user_id=first.id, state="deleted") == []


def test_deleted_state_filtering_does_not_bypass_user_scoping(db_session):
    owner = make_user(db_session, "Owner")
    stranger = make_user(db_session, "Stranger")
    stranger_memory = store(db_session, stranger, "Stranger's secret")
    delete(db_session, stranger, stranger_memory)

    listed = memory_service.list_memories(db_session, user_id=owner.id, state="deleted")

    assert listed == []
    assert all("Stranger" not in memory.content for memory in listed)


# --------------------------------------------------------------------------- #
# D. Pagination and ordering
# --------------------------------------------------------------------------- #


def test_pagination_pages_through_deleted_records_without_repeats(db_session):
    user = make_user(db_session)
    removed = [store(db_session, user, f"Gone {index}") for index in range(5)]
    for memory_id in removed:
        delete(db_session, user, memory_id)

    pages = [
        memory_service.list_memories(
            db_session, user_id=user.id, state="deleted", limit=2, offset=offset
        )
        for offset in (0, 2, 4)
    ]

    seen = [memory.id for page in pages for memory in page]
    assert [len(page) for page in pages] == [2, 2, 1]
    assert len(seen) == len(set(seen)) == 5
    assert set(seen) == set(removed)


def test_deleted_listing_ordering_matches_the_normal_listing(db_session):
    user = make_user(db_session)
    removed = [store(db_session, user, f"Gone {index}") for index in range(3)]
    for memory_id in removed:
        delete(db_session, user, memory_id)

    deleted_order = [
        memory.id
        for memory in memory_service.list_memories(db_session, user_id=user.id, state="deleted")
    ]
    expected = list(
        db_session.scalars(
            select(Memory.id)
            .where(Memory.user_id == user.id, Memory.deleted_at.is_not(None))
            .order_by(Memory.created_at.desc())
        ).all()
    )

    assert deleted_order == expected


# --------------------------------------------------------------------------- #
# E. Lifecycle protection
# --------------------------------------------------------------------------- #


def test_a_deleted_memory_is_not_retrieved(db_session):
    user = make_user(db_session)
    memory_id = store(db_session, user, "Prefers dark mode")
    delete(db_session, user, memory_id)

    surfaced = memory_service.retrieve(
        db_session, user_id=user.id, query_text="dark mode", record_access=False
    )

    assert surfaced == []


def test_a_deleted_memory_is_not_a_duplicate_target(db_session):
    user = make_user(db_session)
    memory_id = store(db_session, user, "Is learning Python for backend work")
    delete(db_session, user, memory_id)

    duplicate = memory_service.find_duplicate(
        db_session,
        user_id=user.id,
        content="Is learning Python for backend work",
        memory_type="personal_fact",
        embedding=None,
    )

    assert duplicate is None


def test_a_deleted_memory_cannot_be_edited(db_session):
    user = make_user(db_session)
    memory_id = store(db_session, user, "Outdated fact")
    delete(db_session, user, memory_id)

    with pytest.raises(ConflictError, match="deleted memories cannot be edited"):
        memory_service.update_memory(
            db_session, user_id=user.id, memory_id=memory_id, changes={"content": "new text"}
        )


def test_a_deleted_memory_cannot_be_confirmed(db_session):
    user = make_user(db_session)
    memory_id = store(db_session, user, "Outdated fact")
    delete(db_session, user, memory_id)

    with pytest.raises(ConflictError):
        memory_service.confirm_memory(db_session, user_id=user.id, memory_id=memory_id)


def test_a_deleted_memory_cannot_join_a_conflict_review(db_session):
    user = make_user(db_session)
    first = store(db_session, user, "Lives in Bengaluru")
    second = store(db_session, user, "Lives in Delhi")
    delete(db_session, user, second)

    with pytest.raises(ConflictError, match="only active, non-superseded memories"):
        memory_service.flag_memory_conflict(
            db_session, user_id=user.id, memory_id=first, related_memory_id=second
        )


def test_deleting_twice_keeps_the_record_and_its_history(db_session):
    user = make_user(db_session)
    memory_id = store(db_session, user, "Deleted once")
    delete(db_session, user, memory_id)
    delete(db_session, user, memory_id)

    listed = memory_service.list_memories(db_session, user_id=user.id, state="deleted")
    versions = memory_service.list_memory_versions(db_session, user_id=user.id, memory_id=memory_id)

    assert ids(listed) == {memory_id}
    assert [version.version for version in versions] == [1]


def test_deleting_someone_elses_memory_is_still_refused(db_session):
    owner = make_user(db_session, "Owner")
    stranger = make_user(db_session, "Stranger")
    memory_id = store(db_session, owner, "Owner's fact")

    with pytest.raises(NotFoundError):
        delete(db_session, stranger, memory_id)

    assert db_session.scalar(select(func.count()).select_from(Memory)) is not None
    assert ids(memory_service.list_memories(db_session, user_id=owner.id, state="active")) == {
        memory_id
    }

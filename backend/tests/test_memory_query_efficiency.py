"""Query-count guards for memory listing and version history.

The brief behind this work assumed an N+1 when loading memories and their
version histories. Measuring the real paths showed there is none in the backend:
listing 1, 5 or 20 memories costs the same number of statements, serialising the
rows issues nothing, and a version-history request costs a fixed two selects
whatever the number of versions.

So there is no production change to make here. What can be added is the guard
that keeps it that way: these tests count statements at the cursor level, on a
real PostgreSQL, and fail if a future change starts issuing a query per row.

The N+1 that does exist is at the HTTP layer — the Memory Center asks for
`/memories/{id}/versions` once per disputed memory, so N memories cost 2N selects
on the server. Removing that needs either a batched endpoint or the conflict pair
exposed in the list payload, both of which change the API contract.
"""

import uuid

import pytest
from sqlalchemy import event

from app.models.account import User
from app.schemas.memory import MemoryOut
from app.services import memory_service

VERSIONS_PER_MEMORY = 3


@pytest.fixture
def statements(database_engine):
    """Every statement the engine sends, in order."""
    seen: list[str] = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        seen.append(" ".join(statement.split()))

    event.listen(database_engine, "before_cursor_execute", before_cursor_execute)
    try:
        yield seen
    finally:
        event.remove(database_engine, "before_cursor_execute", before_cursor_execute)


def fresh(session) -> None:
    """Drop the identity map so the next read has to hit the database.

    Without this, rows created in the test are still in the session and a lazy
    load is answered from memory — which is exactly how a query-count test ends
    up passing while production issues one query per row.
    """
    session.expunge_all()


def count(statements: list[str], action):
    """Run `action` and return (result, number of SELECTs it issued).

    Only reads are counted: transaction bookkeeping (BEGIN, SAVEPOINT, COMMIT)
    is noise here, and a write is never the N+1 shape this guards against.
    """
    statements.clear()
    result = action()
    return result, sum(1 for statement in statements if statement.upper().startswith("SELECT"))


def make_user(session) -> User:
    user = User(
        name="Query Count",
        email=f"qc-{uuid.uuid4().hex[:12]}@example.com",
        password_hash="scrypt$placeholder",
    )
    session.add(user)
    session.commit()
    return user


def seed(session, user: User, count: int) -> list:
    """`count` memories, each with VERSIONS_PER_MEMORY stored versions."""
    memories = []
    for index in range(count):
        memory = memory_service.create_memory(
            session,
            user_id=user.id,
            content=f"Fact {index} about the user, revision one",
            memory_type="personal_fact",
        )
        for revision in range(2, VERSIONS_PER_MEMORY + 1):
            memory_service.update_memory(
                session,
                user_id=user.id,
                memory_id=memory.id,
                changes={"content": f"Fact {index} about the user, revision {revision}"},
            )
        memories.append(memory)
    return memories


def test_listing_memories_issues_the_same_number_of_statements_for_any_row_count(
    db_session, statements
):
    """The listing must not fetch versions, or anything else, per row."""
    counts = {}
    for size in (1, 5, 20):
        user = make_user(db_session)
        seed(db_session, user, size)
        fresh(db_session)

        rows, issued = count(
            statements,
            lambda owner=user.id: memory_service.list_memories(
                db_session, user_id=owner, limit=200
            ),
        )

        assert len(rows) == size
        counts[size] = issued

    assert len(set(counts.values())) == 1, f"query count grew with rows: {counts}"


def test_serialising_listed_memories_issues_no_statements(db_session, statements):
    """The response model must stay free of relationships that would lazy-load."""
    user = make_user(db_session)
    seed(db_session, user, 5)
    fresh(db_session)
    rows = memory_service.list_memories(db_session, user_id=user.id, limit=200)

    payload, issued = count(statements, lambda: [MemoryOut.model_validate(row) for row in rows])

    assert len(payload) == 5
    assert issued == 0


def test_a_version_history_request_costs_a_constant_number_of_selects(db_session, statements):
    """Two selects — the ownership check and the history — whatever the history size."""
    user = make_user(db_session)
    memories = seed(db_session, user, 1)
    short = memories[0]

    long_memory = memory_service.create_memory(
        db_session, user_id=user.id, content="Another fact, revision one"
    )
    for revision in range(2, 8):
        memory_service.update_memory(
            db_session,
            user_id=user.id,
            memory_id=long_memory.id,
            changes={"content": f"Another fact, revision {revision}"},
        )

    fresh(db_session)
    short_versions, short_issued = count(
        statements,
        lambda: memory_service.list_memory_versions(
            db_session, user_id=user.id, memory_id=short.id
        ),
    )
    long_versions, long_issued = count(
        statements,
        lambda: memory_service.list_memory_versions(
            db_session, user_id=user.id, memory_id=long_memory.id
        ),
    )

    assert len(short_versions) == VERSIONS_PER_MEMORY
    assert len(long_versions) == 7
    assert short_issued == long_issued, (short_issued, long_issued)
    # A lower number is an improvement; a higher one is the regression this guards.
    assert short_issued <= 2


def test_the_cost_per_memory_stays_flat_when_histories_are_requested_in_a_loop(
    db_session, statements
):
    """The per-memory cost is fixed, so the server's cost is linear, not quadratic.

    This is the HTTP-level pattern the Memory Center uses today (one history
    request per disputed memory). It is recorded as a flat per-memory cost, not
    as an expected total, so a future batched endpoint is free to make the total
    smaller without this test objecting.
    """
    user = make_user(db_session)
    memories = seed(db_session, user, 4)

    def one_history(memory_id) -> int:
        fresh(db_session)
        _, issued = count(
            statements,
            lambda: memory_service.list_memory_versions(
                db_session, user_id=user.id, memory_id=memory_id
            ),
        )
        return issued

    memory_ids = [memory.id for memory in memories]
    per_memory = [one_history(memory_id) for memory_id in memory_ids]

    assert len(set(per_memory)) == 1, f"per-memory cost varied: {per_memory}"


def test_listing_does_not_touch_another_users_versions(db_session, statements):
    """A listing is scoped to its owner, so it cannot surface anyone else's history."""
    owner = make_user(db_session)
    other = make_user(db_session)
    seed(db_session, owner, 2)
    seed(db_session, other, 3)
    fresh(db_session)

    rows = memory_service.list_memories(db_session, user_id=owner.id, limit=200)
    assert {row.user_id for row in rows} == {owner.id}

    payload, _ = count(statements, lambda: [MemoryOut.model_validate(row) for row in rows])
    assert all(item.content.startswith("Fact") for item in payload)

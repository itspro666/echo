"""Batch version-history endpoint: contract, isolation and query count.

Runs against PostgreSQL, because the behaviour that matters — one ownership
check, one history query, nothing from another user — only exists there.
"""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user, get_session
from app.api.v1.routes.memories import MAX_VERSION_BATCH_IDS, _parse_memory_ids
from app.core.errors import EchoError
from app.main import create_app
from app.models.account import User
from app.models.memory import Memory
from app.services import memory_service


def count_selects(statements: list[str], action):
    statements.clear()
    result = action()
    return result, sum(1 for statement in statements if statement.upper().startswith("SELECT"))


def make_user(session, name: str = "Batch User") -> User:
    user = User(
        name=name,
        email=f"batch-{uuid.uuid4().hex[:12]}@example.com",
        password_hash="scrypt$placeholder",
    )
    session.add(user)
    session.commit()
    return user


def make_memory(session, user: User, label: str, versions: int = 3) -> uuid.UUID:
    memory = memory_service.create_memory(
        session, user_id=user.id, content=f"{label} revision one", memory_type="personal_fact"
    )
    for revision in range(2, versions + 1):
        memory_service.update_memory(
            session,
            user_id=user.id,
            memory_id=memory.id,
            changes={"content": f"{label} revision {revision}"},
        )
    return memory.id


# --------------------------------------------------------------------------- #
# Basic behaviour
# --------------------------------------------------------------------------- #


def test_one_memory_returns_its_history_in_version_order(db_session):
    user = make_user(db_session)
    memory_id = make_memory(db_session, user, "Only memory")

    histories = memory_service.list_memory_versions_batch(
        db_session, user_id=user.id, memory_ids=[memory_id]
    )

    assert list(histories) == [memory_id]
    versions = histories[memory_id]
    assert [version.version for version in versions] == [1, 2, 3]
    assert [version.content for version in versions] == [
        "Only memory revision one",
        "Only memory revision 2",
        "Only memory revision 3",
    ]


def test_several_memories_are_grouped_under_the_right_id(db_session):
    user = make_user(db_session)
    short = make_memory(db_session, user, "Short", versions=1)
    medium = make_memory(db_session, user, "Medium", versions=2)
    long = make_memory(db_session, user, "Long", versions=4)

    histories = memory_service.list_memory_versions_batch(
        db_session, user_id=user.id, memory_ids=[short, medium, long]
    )

    assert set(histories) == {short, medium, long}
    assert [len(histories[key]) for key in (short, medium, long)] == [1, 2, 4]
    for key, label in ((short, "Short"), (medium, "Medium"), (long, "Long")):
        assert all(version.content.startswith(label) for version in histories[key])


def test_a_memory_without_versions_gets_an_empty_list(db_session):
    user = make_user(db_session)
    bare = Memory(
        user_id=user.id,
        content="Inserted without a version row",
        memory_type="personal_fact",
        state="active",
        importance_score=0.5,
        confidence_score=0.5,
        verification_status="ai_extracted",
        tags=[],
    )
    db_session.add(bare)
    db_session.commit()

    histories = memory_service.list_memory_versions_batch(
        db_session, user_id=user.id, memory_ids=[bare.id]
    )

    assert histories == {bare.id: []}


def test_duplicate_ids_return_one_history_without_duplicated_versions(db_session):
    user = make_user(db_session)
    memory_id = make_memory(db_session, user, "Duplicated")

    histories = memory_service.list_memory_versions_batch(
        db_session, user_id=user.id, memory_ids=[memory_id, memory_id, memory_id]
    )

    assert list(histories) == [memory_id]
    assert [version.version for version in histories[memory_id]] == [1, 2, 3]


def test_empty_id_list_returns_nothing(db_session):
    user = make_user(db_session)
    make_memory(db_session, user, "Unrelated")

    assert (
        memory_service.list_memory_versions_batch(db_session, user_id=user.id, memory_ids=[]) == {}
    )


def test_invalid_ids_are_rejected_before_any_query(db_session):
    with pytest.raises(EchoError, match="comma-separated UUIDs"):
        _parse_memory_ids("not-a-uuid")


def test_blank_entries_are_ignored(db_session):
    first = uuid.uuid4()
    assert _parse_memory_ids(f" {first} , ,") == [first]


def test_oversized_batches_are_rejected():
    too_many = ",".join(str(uuid.uuid4()) for _ in range(MAX_VERSION_BATCH_IDS + 1))

    with pytest.raises(EchoError, match=f"at most {MAX_VERSION_BATCH_IDS}"):
        _parse_memory_ids(too_many)


def test_the_maximum_batch_size_is_accepted(db_session):
    user = make_user(db_session)
    memory_ids = [make_memory(db_session, user, f"Bulk {index}", versions=1) for index in range(5)]
    padded = memory_ids + [uuid.uuid4() for _ in range(MAX_VERSION_BATCH_IDS - len(memory_ids))]

    parsed = _parse_memory_ids(",".join(str(value) for value in padded))
    histories = memory_service.list_memory_versions_batch(
        db_session, user_id=user.id, memory_ids=parsed
    )

    assert len(parsed) == MAX_VERSION_BATCH_IDS
    assert set(histories) == set(memory_ids)


# --------------------------------------------------------------------------- #
# Isolation
# --------------------------------------------------------------------------- #


def test_another_users_memory_is_absent_and_leaks_nothing(db_session):
    owner = make_user(db_session, "Owner")
    stranger = make_user(db_session, "Stranger")
    mine = make_memory(db_session, owner, "Mine")
    theirs = make_memory(db_session, stranger, "Theirs")

    histories = memory_service.list_memory_versions_batch(
        db_session, user_id=owner.id, memory_ids=[mine, theirs]
    )

    assert set(histories) == {mine}
    contents = [version.content for versions in histories.values() for version in versions]
    assert not any("Theirs" in content for content in contents)


def test_a_batch_of_only_foreign_ids_returns_an_empty_mapping(db_session):
    owner = make_user(db_session, "Owner")
    stranger = make_user(db_session, "Stranger")
    theirs = make_memory(db_session, stranger, "Theirs")

    histories = memory_service.list_memory_versions_batch(
        db_session, user_id=owner.id, memory_ids=[theirs]
    )

    assert histories == {}


def test_nonexistent_ids_are_indistinguishable_from_foreign_ones(db_session):
    user = make_user(db_session, "Owner")
    make_memory(db_session, user, "Mine")

    histories = memory_service.list_memory_versions_batch(
        db_session, user_id=user.id, memory_ids=[uuid.uuid4()]
    )

    assert histories == {}


def test_soft_deleted_memories_keep_their_history_visible_to_the_owner(db_session):
    """Parity with the single-memory endpoint, which does not filter deleted rows."""
    user = make_user(db_session)
    memory_id = make_memory(db_session, user, "Deleted later")
    memory_service.delete_memory(db_session, user_id=user.id, memory_id=memory_id)

    histories = memory_service.list_memory_versions_batch(
        db_session, user_id=user.id, memory_ids=[memory_id]
    )

    assert [version.version for version in histories[memory_id]] == [1, 2, 3]


# --------------------------------------------------------------------------- #
# Query efficiency
# --------------------------------------------------------------------------- #


def test_the_batch_costs_the_same_two_selects_for_any_number_of_memories(db_session, statements):
    user = make_user(db_session)
    counts = {}
    memory_ids: list[uuid.UUID] = []

    for size in (1, 5, 20):
        while len(memory_ids) < size:
            memory_ids.append(make_memory(db_session, user, f"Query {len(memory_ids)}"))
        db_session.expunge_all()

        _, issued = count_selects(
            statements,
            lambda ids=tuple(memory_ids[:size]): memory_service.list_memory_versions_batch(
                db_session, user_id=user.id, memory_ids=list(ids)
            ),
        )
        counts[size] = issued

    assert len(set(counts.values())) == 1, f"query count grew with batch size: {counts}"
    assert counts[1] == 2


def test_the_batch_is_not_slower_per_memory_than_single_requests(db_session, statements):
    """The point of the batch: one pair of queries instead of a pair per memory."""
    user = make_user(db_session)
    memory_ids = [make_memory(db_session, user, f"Compare {index}") for index in range(6)]
    db_session.expunge_all()

    _, batch_issued = count_selects(
        statements,
        lambda: memory_service.list_memory_versions_batch(
            db_session, user_id=user.id, memory_ids=memory_ids
        ),
    )

    _, single_issued = count_selects(
        statements,
        lambda: [
            memory_service.list_memory_versions(db_session, user_id=user.id, memory_id=memory_id)
            for memory_id in memory_ids
        ],
    )

    assert batch_issued == 2
    assert single_issued == 12
    assert batch_issued < single_issued


# --------------------------------------------------------------------------- #
# HTTP contract
# --------------------------------------------------------------------------- #


@pytest.fixture
def client(db_session):
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=db_session.info["user_id"]
    )
    app.dependency_overrides[get_session] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def api_user(db_session):
    user = make_user(db_session, "API User")
    db_session.info["user_id"] = user.id
    return user


def test_the_endpoint_returns_histories_keyed_by_memory_id(client, api_user, db_session):
    memory_id = make_memory(db_session, api_user, "Via HTTP")

    response = client.get(f"/api/v1/memories/versions?ids={memory_id}")

    assert response.status_code == 200
    body = response.json()
    assert list(body["versions"]) == [str(memory_id)]
    versions = body["versions"][str(memory_id)]
    assert [item["version"] for item in versions] == [1, 2, 3]
    # The existing version schema is preserved field for field.
    assert set(versions[0]) == {
        "id",
        "version",
        "content",
        "change_reason",
        "changed_by",
        "source_message_id",
        "source_conversation_id",
        "related_memory_id",
        "created_at",
    }


def test_the_endpoint_without_ids_returns_an_empty_mapping(client, api_user):
    response = client.get("/api/v1/memories/versions")

    assert response.status_code == 200
    assert response.json() == {"versions": {}}


def test_the_endpoint_rejects_a_malformed_id(client, api_user):
    response = client.get("/api/v1/memories/versions?ids=not-a-uuid")

    assert response.status_code == 400
    assert response.json()["error"]["code"]


def test_the_endpoint_omits_other_users_memories(client, api_user, db_session):
    stranger = make_user(db_session, "Stranger")
    theirs = make_memory(db_session, stranger, "Theirs")
    mine = make_memory(db_session, api_user, "Mine")

    response = client.get(f"/api/v1/memories/versions?ids={mine},{theirs}")

    assert response.status_code == 200
    assert list(response.json()["versions"]) == [str(mine)]


def test_the_single_memory_endpoint_keeps_its_404(client, api_user):
    response = client.get(f"/api/v1/memories/{uuid.uuid4()}/versions")

    assert response.status_code == 404

"""Knowledge graph: what the read API returns and what the schema allows.

`GET /api/v1/graph` is the only graph endpoint, and no application code writes
`memory_entities` or `memory_relationships` today — entity extraction does not
populate them yet. The rows in these tests are therefore inserted through the
models, which is how the tables are defined; everything the API returns, and
every ownership and constraint rule around it, is exercised for real.
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models.memory import MemoryEntity, MemoryRelationship


def add_entity(session, user, name: str, entity_type: str = "topic") -> MemoryEntity:
    entity = MemoryEntity(
        user_id=user.id, name=name, entity_type=entity_type, description=f"{name} description"
    )
    session.add(entity)
    session.commit()
    return entity


def add_edge(
    session,
    user,
    source: MemoryEntity,
    target: MemoryEntity,
    relationship_type: str = "related_to",
) -> MemoryRelationship:
    edge = MemoryRelationship(
        user_id=user.id,
        source_entity_id=source.id,
        target_entity_id=target.id,
        relationship_type=relationship_type,
        confidence_score=0.75,
        created_at=datetime.now(UTC),
    )
    session.add(edge)
    session.commit()
    return edge


def graph(client, headers, query: str = "") -> dict:
    response = client.get(f"/api/v1/graph{query}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


# --------------------------------------------------------------------------- #
# Reading the graph
# --------------------------------------------------------------------------- #


def test_a_user_sees_only_their_own_entities_and_edges(api_client, db_session, user_with_token):
    alice, alice_headers = user_with_token("Alice")
    bob, bob_headers = user_with_token("Bob")
    alice_a = add_entity(db_session, alice, "Bengaluru", "place")
    alice_b = add_entity(db_session, alice, "Python", "topic")
    alice_edge = add_edge(db_session, alice, alice_a, alice_b, "lives_in")
    bob_a = add_entity(db_session, bob, "Delhi", "place")
    bob_b = add_entity(db_session, bob, "Rust", "topic")
    add_edge(db_session, bob, bob_a, bob_b, "lives_in")

    alice_graph = graph(api_client, alice_headers)
    bob_graph = graph(api_client, bob_headers)

    assert {node["id"] for node in alice_graph["nodes"]} == {str(alice_a.id), str(alice_b.id)}
    assert [edge["id"] for edge in alice_graph["edges"]] == [str(alice_edge.id)]
    assert {node["label"] for node in bob_graph["nodes"]} == {"Delhi", "Rust"}
    assert alice_edge.id not in {uuid.UUID(edge["id"]) for edge in bob_graph["edges"]}


def test_a_new_user_has_an_empty_graph(api_client, user_with_token):
    _user, headers = user_with_token("Newcomer")

    assert graph(api_client, headers) == {"nodes": [], "edges": []}


def test_the_graph_requires_authentication(api_client):
    assert api_client.get("/api/v1/graph").status_code == 401
    assert (
        api_client.get("/api/v1/graph", headers={"Authorization": "Bearer nonsense"}).status_code
        == 401
    )


def test_the_limit_bounds_nodes_and_edges_and_is_validated(api_client, db_session, user_with_token):
    user, headers = user_with_token("Limited")
    first = add_entity(db_session, user, "One")
    second = add_entity(db_session, user, "Two")
    add_edge(db_session, user, first, second)

    assert len(graph(api_client, headers, "?limit=1")["nodes"]) == 1
    assert len(graph(api_client, headers, "?limit=1")["edges"]) <= 2
    assert api_client.get("/api/v1/graph?limit=0", headers=headers).status_code == 422
    assert api_client.get("/api/v1/graph?limit=1001", headers=headers).status_code == 422


def test_the_graph_reports_the_stored_node_and_edge_fields(api_client, db_session, user_with_token):
    user, headers = user_with_token("Shape")
    source = add_entity(db_session, user, "Bengaluru", "place")
    target = add_entity(db_session, user, "Python", "topic")
    edge = add_edge(db_session, user, source, target, "related_to")

    body = graph(api_client, headers)

    node = next(node for node in body["nodes"] if node["id"] == str(source.id))
    assert node == {
        "id": str(source.id),
        "label": "Bengaluru",
        "type": "place",
        "description": "Bengaluru description",
    }
    assert body["edges"] == [
        {
            "id": str(edge.id),
            "source": str(source.id),
            "target": str(target.id),
            "type": "related_to",
            "confidence": 0.75,
        }
    ]


def test_an_edge_owned_by_another_user_is_never_returned(api_client, db_session, user_with_token):
    alice, alice_headers = user_with_token("Alice")
    bob, _bob_headers = user_with_token("Bob")
    add_entity(db_session, alice, "Alice's topic")
    bob_a = add_entity(db_session, bob, "Bob's place", "place")
    bob_b = add_entity(db_session, bob, "Bob's topic")
    add_edge(db_session, bob, bob_a, bob_b)

    body = graph(api_client, alice_headers)

    assert body["edges"] == []


def test_an_edge_owned_by_someone_else_between_my_entities_is_not_returned(
    api_client, db_session, user_with_token
):
    """Ownership of the edge itself counts, not just ownership of its endpoints."""
    alice, alice_headers = user_with_token("Alice")
    bob, _bob_headers = user_with_token("Bob")
    first = add_entity(db_session, alice, "Alice's topic")
    second = add_entity(db_session, alice, "Alice's second topic")
    add_edge(db_session, bob, first, second)

    body = graph(api_client, alice_headers)

    assert body["edges"] == []
    assert {node["label"] for node in body["nodes"]} == {
        "Alice's topic",
        "Alice's second topic",
    }


def test_an_edge_pointing_at_another_users_entity_is_not_exposed(
    api_client, db_session, user_with_token
):
    """A row whose owner disagrees with its endpoints must not leak those endpoints."""
    alice, alice_headers = user_with_token("Alice")
    bob, _bob_headers = user_with_token("Bob")
    alice_entity = add_entity(db_session, alice, "Alice's topic")
    bob_entity = add_entity(db_session, bob, "Bob's secret place", "place")
    add_edge(db_session, alice, alice_entity, bob_entity)

    body = graph(api_client, alice_headers)

    assert body["edges"] == []
    assert str(bob_entity.id) not in {node["id"] for node in body["nodes"]}


# --------------------------------------------------------------------------- #
# What the schema allows
# --------------------------------------------------------------------------- #


def test_entity_names_are_unique_per_user_but_not_across_users(db_session, user_with_token):
    alice, _alice_headers = user_with_token("Alice")
    bob, _bob_headers = user_with_token("Bob")
    add_entity(db_session, alice, "Python")

    add_entity(db_session, bob, "Python")
    assert (
        db_session.scalar(
            select(func.count()).select_from(MemoryEntity).where(MemoryEntity.name == "Python")
        )
        == 2
    )

    with pytest.raises(IntegrityError):
        db_session.add(MemoryEntity(user_id=alice.id, name="Python", entity_type="topic"))
        db_session.commit()
    db_session.rollback()


def test_an_edge_must_reference_entities_that_exist(db_session, user_with_token):
    user, _headers = user_with_token("Dangling")
    real = add_entity(db_session, user, "Real")

    for source_id, target_id in ((uuid.uuid4(), real.id), (real.id, uuid.uuid4())):
        with pytest.raises(IntegrityError):
            db_session.add(
                MemoryRelationship(
                    user_id=user.id,
                    source_entity_id=source_id,
                    target_entity_id=target_id,
                    relationship_type="related_to",
                    confidence_score=0.5,
                    created_at=datetime.now(UTC),
                )
            )
            db_session.commit()
        db_session.rollback()

    assert db_session.scalar(select(func.count()).select_from(MemoryRelationship)) == 0


def test_the_same_edge_cannot_be_stored_twice(db_session, user_with_token):
    user, _headers = user_with_token("Duplicate")
    source = add_entity(db_session, user, "Source")
    target = add_entity(db_session, user, "Target")
    add_edge(db_session, user, source, target, "related_to")

    with pytest.raises(IntegrityError):
        add_edge(db_session, user, source, target, "related_to")
    db_session.rollback()

    # A different relationship type between the same pair is allowed.
    add_edge(db_session, user, source, target, "part_of")
    assert db_session.scalar(select(func.count()).select_from(MemoryRelationship)) == 2


def test_an_entity_must_belong_to_someone(db_session):
    with pytest.raises(IntegrityError):
        db_session.add(MemoryEntity(user_id=None, name="Orphan", entity_type="topic"))
        db_session.commit()
    db_session.rollback()


def test_deleting_an_entity_removes_its_edges(api_client, db_session, user_with_token):
    user, headers = user_with_token("Cascade")
    source = add_entity(db_session, user, "Source")
    target = add_entity(db_session, user, "Target")
    add_edge(db_session, user, source, target)
    assert len(graph(api_client, headers)["edges"]) == 1

    db_session.delete(source)
    db_session.commit()

    assert graph(api_client, headers)["edges"] == []
    assert db_session.scalar(select(func.count()).select_from(MemoryRelationship)) == 0


def test_a_rejected_edge_leaves_no_partial_graph(db_session, user_with_token):
    user, _headers = user_with_token("Atomic")
    source = add_entity(db_session, user, "Source")
    before = db_session.scalar(select(func.count()).select_from(MemoryEntity))

    with pytest.raises(IntegrityError):
        db_session.add(
            MemoryRelationship(
                user_id=user.id,
                source_entity_id=source.id,
                target_entity_id=uuid.uuid4(),
                relationship_type="related_to",
                confidence_score=0.5,
                created_at=datetime.now(UTC),
            )
        )
        db_session.commit()
    db_session.rollback()

    assert db_session.scalar(select(func.count()).select_from(MemoryRelationship)) == 0
    assert db_session.scalar(select(func.count()).select_from(MemoryEntity)) == before

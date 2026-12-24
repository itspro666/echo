"""Mood journal: self-reported entries, private to their author.

The mood API has no update or delete endpoint, so those operations are asserted
as absent rather than invented; what exists is creation, listing and the
ownership rules around them.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.models.insights import MoodLog


def count(session, *criteria) -> int:
    session.expire_all()
    return int(session.scalar(select(func.count()).select_from(MoodLog).where(*criteria)) or 0)


def log_mood(client, headers, **overrides):
    payload = {"mood_score": 4, "emotion_label": "calm", "user_note": "quiet day", **overrides}
    response = client.post("/api/v1/mood", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


# --------------------------------------------------------------------------- #
# Creation
# --------------------------------------------------------------------------- #


def test_a_user_can_log_a_mood_entry(api_client, db_session, user_with_token):
    user, headers = user_with_token("Journal")

    body = log_mood(api_client, headers, mood_score=5, user_note="shipped the fix")

    assert body["mood_score"] == 5
    assert body["emotion_label"] == "calm"
    assert body["user_note"] == "shipped the fix"
    stored = db_session.get(MoodLog, uuid.UUID(body["id"]))
    assert stored is not None
    assert stored.user_id == user.id
    assert stored.created_at is not None


def test_the_mood_score_must_be_between_one_and_five(api_client, db_session, user_with_token):
    _user, headers = user_with_token("Range")

    for payload in ({"mood_score": 0}, {"mood_score": 6}, {"mood_score": -1}, {}):
        response = api_client.post("/api/v1/mood", json=payload, headers=headers)
        assert response.status_code == 422, payload
    assert count(db_session) == 0


def test_the_label_and_note_are_length_limited(api_client, db_session, user_with_token):
    _user, headers = user_with_token("Length")

    assert (
        api_client.post(
            "/api/v1/mood", json={"mood_score": 3, "emotion_label": "x" * 61}, headers=headers
        ).status_code
        == 422
    )
    assert (
        api_client.post(
            "/api/v1/mood", json={"mood_score": 3, "user_note": "x" * 2001}, headers=headers
        ).status_code
        == 422
    )
    assert count(db_session) == 0


def test_a_client_cannot_assign_an_entry_to_another_user(api_client, db_session, user_with_token):
    alice, alice_headers = user_with_token("Alice")
    bob, _bob_headers = user_with_token("Bob")

    body = log_mood(api_client, alice_headers, user_id=str(bob.id))

    stored = db_session.get(MoodLog, uuid.UUID(body["id"]))
    assert stored.user_id == alice.id
    assert count(db_session, MoodLog.user_id == bob.id) == 0


def test_logging_a_mood_requires_authentication(api_client, db_session):
    assert api_client.post("/api/v1/mood", json={"mood_score": 3}).status_code == 401
    assert (
        api_client.post(
            "/api/v1/mood",
            json={"mood_score": 3},
            headers={"Authorization": "Bearer not-a-real-token"},
        ).status_code
        == 401
    )
    assert count(db_session) == 0


# --------------------------------------------------------------------------- #
# Retrieval and privacy
# --------------------------------------------------------------------------- #


def test_listing_returns_only_the_callers_entries(api_client, user_with_token):
    _alice, alice_headers = user_with_token("Alice")
    _bob, bob_headers = user_with_token("Bob")
    log_mood(api_client, alice_headers, user_note="Alice's private note")
    log_mood(api_client, alice_headers, user_note="Alice's second note")
    log_mood(api_client, bob_headers, user_note="Bob's private note")

    alice_notes = {
        entry["user_note"] for entry in api_client.get("/api/v1/mood", headers=alice_headers).json()
    }
    bob_notes = {
        entry["user_note"] for entry in api_client.get("/api/v1/mood", headers=bob_headers).json()
    }

    assert alice_notes == {"Alice's private note", "Alice's second note"}
    assert bob_notes == {"Bob's private note"}


def test_an_empty_journal_returns_an_empty_list(api_client, user_with_token):
    _user, headers = user_with_token("Empty")

    response = api_client.get("/api/v1/mood", headers=headers)

    assert response.status_code == 200
    assert response.json() == []


def test_listing_requires_authentication(api_client):
    assert api_client.get("/api/v1/mood").status_code == 401


def test_entries_are_listed_newest_first(api_client, db_session, user_with_token):
    user, headers = user_with_token("Order")
    oldest = log_mood(api_client, headers, user_note="oldest")
    middle = log_mood(api_client, headers, user_note="middle")
    newest = log_mood(api_client, headers, user_note="newest")
    now = datetime.now(UTC)
    db_session.get(MoodLog, uuid.UUID(oldest["id"])).created_at = now - timedelta(days=2)
    db_session.get(MoodLog, uuid.UUID(middle["id"])).created_at = now - timedelta(days=1)
    db_session.get(MoodLog, uuid.UUID(newest["id"])).created_at = now
    db_session.commit()

    listed = api_client.get("/api/v1/mood", headers=headers).json()

    assert [entry["user_note"] for entry in listed] == ["newest", "middle", "oldest"]
    assert count(db_session, MoodLog.user_id == user.id) == 3


def test_the_limit_bounds_the_listing_and_is_validated(api_client, user_with_token):
    _user, headers = user_with_token("Limit")
    for index in range(3):
        log_mood(api_client, headers, user_note=f"entry {index}")

    assert len(api_client.get("/api/v1/mood?limit=1", headers=headers).json()) == 1
    assert len(api_client.get("/api/v1/mood?limit=3", headers=headers).json()) == 3
    assert api_client.get("/api/v1/mood?limit=0", headers=headers).status_code == 422
    assert api_client.get("/api/v1/mood?limit=366", headers=headers).status_code == 422


def test_an_entry_identifier_cannot_be_used_to_read_or_change_it(
    api_client, db_session, user_with_token
):
    """There is no per-entry route; the entry is only reachable through the owner's list."""
    _alice, alice_headers = user_with_token("Alice")
    _bob, bob_headers = user_with_token("Bob")
    entry = log_mood(api_client, alice_headers, user_note="Alice's private note")

    assert api_client.get(f"/api/v1/mood/{entry['id']}", headers=bob_headers).status_code == 404
    assert (
        api_client.patch(
            f"/api/v1/mood/{entry['id']}", json={"mood_score": 1}, headers=bob_headers
        ).status_code
        == 404
    )
    assert api_client.delete(f"/api/v1/mood/{entry['id']}", headers=bob_headers).status_code == 404
    assert api_client.get("/api/v1/mood", headers=bob_headers).json() == []
    stored = db_session.get(MoodLog, uuid.UUID(entry["id"]))
    assert stored.mood_score == 4


# --------------------------------------------------------------------------- #
# Dates and persistence
# --------------------------------------------------------------------------- #


def test_an_entry_is_stored_with_a_timezone_aware_utc_timestamp(
    api_client, db_session, user_with_token
):
    _user, headers = user_with_token("Clock")
    before = datetime.now(UTC)

    body = log_mood(api_client, headers)

    after = datetime.now(UTC)
    stored = db_session.get(MoodLog, uuid.UUID(body["id"]))
    assert stored.created_at.tzinfo is not None
    assert before - timedelta(seconds=5) <= stored.created_at <= after + timedelta(seconds=5)


def test_an_entry_is_written_to_the_database_not_just_the_orm(
    api_client, db_session, user_with_token
):
    """Read it back through a separate session over the same connection.

    The fixture wraps each test in a transaction it rolls back, so a second
    *connection* cannot see the row; a second session can, which is enough to
    show the insert reached PostgreSQL rather than sitting in the identity map.
    """
    from sqlalchemy.orm import Session

    user, headers = user_with_token("Persisted")
    entry = log_mood(api_client, headers, user_note="still here")

    reader = Session(
        bind=db_session.get_bind(),
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    try:
        stored = reader.get(MoodLog, uuid.UUID(entry["id"]))
        assert stored is not None
        assert stored.user_note == "still here"
        assert stored.user_id == user.id
    finally:
        reader.close()


def test_the_journal_never_reaches_another_users_listing(api_client, user_with_token):
    _alice, alice_headers = user_with_token("Alice")
    _bob, bob_headers = user_with_token("Bob")
    log_mood(api_client, alice_headers, user_note="Alice's private note")

    listed = api_client.get("/api/v1/mood?limit=365", headers=bob_headers).json()

    assert listed == []

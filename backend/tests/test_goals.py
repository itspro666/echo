"""Goals and milestones through the real API against the migrated database.

Everything here goes through the FastAPI routes with a real bearer token, so the
authentication dependency and the ownership filters are exercised as they ship.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select

from app.models.goals import Goal, GoalMilestone


def count(session, model, *criteria) -> int:
    session.expire_all()
    return int(session.scalar(select(func.count()).select_from(model).where(*criteria)) or 0)


def create_goal(client, headers, **overrides):
    payload = {"title": "Ship the goal engine", **overrides}
    response = client.post("/api/v1/goals", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


# --------------------------------------------------------------------------- #
# Creation
# --------------------------------------------------------------------------- #


def test_a_user_can_create_a_goal(api_client, db_session, user_with_token):
    user, headers = user_with_token("Creator")

    body = create_goal(api_client, headers, description="With a description", priority=0.8)

    assert body["title"] == "Ship the goal engine"
    assert body["status"] == "active"
    assert body["priority"] == 0.8
    assert body["progress_percentage"] == 0.0
    assert body["milestones"] == []

    stored = db_session.get(Goal, uuid.UUID(body["id"]))
    assert stored is not None
    assert stored.user_id == user.id
    assert stored.completed_at is None


def test_creating_a_goal_with_milestones_persists_them_in_order(
    api_client, db_session, user_with_token
):
    _user, headers = user_with_token("Milestones")

    body = create_goal(
        api_client,
        headers,
        milestones=[{"title": "First"}, {"title": "Second", "position": 1}],
    )

    assert [item["title"] for item in body["milestones"]] == ["First", "Second"]
    assert [item["status"] for item in body["milestones"]] == ["pending", "pending"]
    assert count(db_session, GoalMilestone, GoalMilestone.goal_id == uuid.UUID(body["id"])) == 2


def test_goal_creation_validates_its_input(api_client, user_with_token):
    _user, headers = user_with_token("Validator")

    assert api_client.post("/api/v1/goals", json={}, headers=headers).status_code == 422
    assert api_client.post("/api/v1/goals", json={"title": ""}, headers=headers).status_code == 422
    assert (
        api_client.post("/api/v1/goals", json={"title": "x" * 201}, headers=headers).status_code
        == 422
    )
    assert (
        api_client.post(
            "/api/v1/goals", json={"title": "ok", "priority": 1.5}, headers=headers
        ).status_code
        == 422
    )
    assert (
        api_client.post(
            "/api/v1/goals", json={"title": "ok", "priority": -0.1}, headers=headers
        ).status_code
        == 422
    )


def test_a_client_cannot_assign_a_goal_to_another_user(api_client, db_session, user_with_token):
    _alice, alice_headers = user_with_token("Alice")
    bob, _bob_headers = user_with_token("Bob")

    body = create_goal(api_client, alice_headers, user_id=str(bob.id))

    stored = db_session.get(Goal, uuid.UUID(body["id"]))
    assert stored is not None
    assert stored.user_id != bob.id
    assert count(db_session, Goal, Goal.user_id == bob.id) == 0


def test_creating_a_goal_requires_authentication(api_client):
    assert api_client.post("/api/v1/goals", json={"title": "No token"}).status_code == 401
    assert (
        api_client.post(
            "/api/v1/goals", json={"title": "Bad token"}, headers={"Authorization": "Bearer nope"}
        ).status_code
        == 401
    )


# --------------------------------------------------------------------------- #
# Retrieval and ownership
# --------------------------------------------------------------------------- #


def test_listing_returns_only_the_callers_goals(api_client, user_with_token):
    _alice, alice_headers = user_with_token("Alice")
    _bob, bob_headers = user_with_token("Bob")
    create_goal(api_client, alice_headers, title="Alice one")
    create_goal(api_client, alice_headers, title="Alice two")
    create_goal(api_client, bob_headers, title="Bob one")

    alice_titles = {
        goal["title"] for goal in api_client.get("/api/v1/goals", headers=alice_headers).json()
    }
    bob_titles = {
        goal["title"] for goal in api_client.get("/api/v1/goals", headers=bob_headers).json()
    }

    assert alice_titles == {"Alice one", "Alice two"}
    assert bob_titles == {"Bob one"}


def test_listing_can_be_filtered_by_status(api_client, user_with_token):
    _user, headers = user_with_token("Filter")
    active = create_goal(api_client, headers, title="Still active")
    done = create_goal(api_client, headers, title="Finished")
    api_client.patch(f"/api/v1/goals/{done['id']}", json={"status": "completed"}, headers=headers)

    completed = api_client.get("/api/v1/goals?status=completed", headers=headers).json()

    assert [goal["id"] for goal in completed] == [done["id"]]
    assert active["id"] not in {goal["id"] for goal in completed}


def test_another_users_goal_is_invisible_and_not_editable(api_client, db_session, user_with_token):
    _alice, alice_headers = user_with_token("Alice")
    _bob, bob_headers = user_with_token("Bob")
    bob_goal = create_goal(api_client, bob_headers, title="Bob's private goal")

    assert api_client.get("/api/v1/goals", headers=alice_headers).json() == []
    response = api_client.patch(
        f"/api/v1/goals/{bob_goal['id']}", json={"title": "hijacked"}, headers=alice_headers
    )
    assert response.status_code == 404
    stored = db_session.get(Goal, uuid.UUID(bob_goal["id"]))
    assert stored is not None
    assert stored.title == "Bob's private goal"


def test_a_missing_goal_reports_not_found(api_client, user_with_token):
    _user, headers = user_with_token("Missing")

    assert (
        api_client.patch(
            f"/api/v1/goals/{uuid.uuid4()}", json={"title": "x"}, headers=headers
        ).status_code
        == 404
    )
    assert api_client.delete(f"/api/v1/goals/{uuid.uuid4()}", headers=headers).status_code == 404


# --------------------------------------------------------------------------- #
# Updates, completion and deletion
# --------------------------------------------------------------------------- #


def test_updating_a_goal_changes_the_supported_fields(api_client, db_session, user_with_token):
    _user, headers = user_with_token("Editor")
    goal = create_goal(api_client, headers)

    response = api_client.patch(
        f"/api/v1/goals/{goal['id']}",
        json={"title": "Renamed", "priority": 0.2, "target_date": "2027-01-31"},
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Renamed"
    assert body["priority"] == 0.2
    assert body["target_date"] == "2027-01-31"
    stored = db_session.get(Goal, uuid.UUID(goal["id"]))
    assert stored.title == "Renamed"
    assert stored.target_date == date(2027, 1, 31)


def test_an_update_cannot_transfer_ownership(api_client, db_session, user_with_token):
    alice, alice_headers = user_with_token("Alice")
    bob, _bob_headers = user_with_token("Bob")
    goal = create_goal(api_client, alice_headers)

    response = api_client.patch(
        f"/api/v1/goals/{goal['id']}", json={"user_id": str(bob.id)}, headers=alice_headers
    )

    assert response.status_code == 200
    stored = db_session.get(Goal, uuid.UUID(goal["id"]))
    assert stored.user_id == alice.id


def test_an_invalid_update_is_rejected(api_client, user_with_token):
    _user, headers = user_with_token("Invalid")
    goal = create_goal(api_client, headers)

    for payload in (
        {"priority": 2},
        {"progress_percentage": 150},
        {"title": ""},
    ):
        response = api_client.patch(f"/api/v1/goals/{goal['id']}", json=payload, headers=headers)
        assert response.status_code == 422, payload


def test_completing_a_goal_records_the_time_and_full_progress(
    api_client, db_session, user_with_token
):
    _user, headers = user_with_token("Completer")
    goal = create_goal(api_client, headers)

    body = api_client.patch(
        f"/api/v1/goals/{goal['id']}", json={"status": "completed"}, headers=headers
    ).json()

    assert body["status"] == "completed"
    assert body["progress_percentage"] == 100.0
    stored = db_session.get(Goal, uuid.UUID(goal["id"]))
    assert stored.completed_at is not None


def test_completing_a_goal_twice_keeps_the_first_timestamp(api_client, db_session, user_with_token):
    _user, headers = user_with_token("Twice")
    goal = create_goal(api_client, headers)
    api_client.patch(f"/api/v1/goals/{goal['id']}", json={"status": "completed"}, headers=headers)
    db_session.expire_all()
    first_time = db_session.get(Goal, uuid.UUID(goal["id"])).completed_at

    api_client.patch(f"/api/v1/goals/{goal['id']}", json={"status": "completed"}, headers=headers)

    db_session.expire_all()
    assert db_session.get(Goal, uuid.UUID(goal["id"])).completed_at == first_time


def test_deleting_a_goal_removes_it_and_its_milestones(api_client, db_session, user_with_token):
    _user, headers = user_with_token("Deleter")
    goal = create_goal(api_client, headers, milestones=[{"title": "Only milestone"}])
    goal_id = uuid.UUID(goal["id"])

    response = api_client.delete(f"/api/v1/goals/{goal['id']}", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"message": "goal deleted"}
    assert api_client.get("/api/v1/goals", headers=headers).json() == []
    db_session.expire_all()
    assert db_session.get(Goal, goal_id) is None
    assert count(db_session, GoalMilestone, GoalMilestone.goal_id == goal_id) == 0


def test_another_user_cannot_delete_a_goal(api_client, db_session, user_with_token):
    _alice, alice_headers = user_with_token("Alice")
    _bob, bob_headers = user_with_token("Bob")
    goal = create_goal(api_client, bob_headers, title="Bob keeps this")

    assert (
        api_client.delete(f"/api/v1/goals/{goal['id']}", headers=alice_headers).status_code == 404
    )
    assert db_session.get(Goal, uuid.UUID(goal["id"])) is not None


# --------------------------------------------------------------------------- #
# Milestones and progress
# --------------------------------------------------------------------------- #


def test_adding_a_milestone_persists_it(api_client, db_session, user_with_token):
    _user, headers = user_with_token("Adder")
    goal = create_goal(api_client, headers)

    response = api_client.post(
        f"/api/v1/goals/{goal['id']}/milestones",
        json={"title": "Write the migration", "position": 2},
        headers=headers,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert body["position"] == 2
    assert count(db_session, GoalMilestone, GoalMilestone.goal_id == uuid.UUID(goal["id"])) == 1


def test_completing_milestones_drives_the_goal_progress(api_client, db_session, user_with_token):
    _user, headers = user_with_token("Progress")
    goal = create_goal(
        api_client,
        headers,
        milestones=[{"title": "One"}, {"title": "Two"}, {"title": "Three"}],
    )
    milestone_ids = [item["id"] for item in goal["milestones"]]

    api_client.post(
        f"/api/v1/goals/{goal['id']}/milestones/{milestone_ids[0]}/complete", headers=headers
    )
    db_session.expire_all()
    assert db_session.get(Goal, uuid.UUID(goal["id"])).progress_percentage == 33.3

    api_client.post(
        f"/api/v1/goals/{goal['id']}/milestones/{milestone_ids[1]}/complete", headers=headers
    )
    db_session.expire_all()
    assert db_session.get(Goal, uuid.UUID(goal["id"])).progress_percentage == 66.7

    last = api_client.post(
        f"/api/v1/goals/{goal['id']}/milestones/{milestone_ids[2]}/complete", headers=headers
    ).json()
    db_session.expire_all()
    assert last["status"] == "completed"
    assert last["completed_at"] is not None
    assert db_session.get(Goal, uuid.UUID(goal["id"])).progress_percentage == 100.0


def test_completing_the_same_milestone_twice_does_not_change_the_progress(
    api_client, db_session, user_with_token
):
    _user, headers = user_with_token("Repeat")
    goal = create_goal(api_client, headers, milestones=[{"title": "One"}, {"title": "Two"}])
    milestone_id = goal["milestones"][0]["id"]

    api_client.post(
        f"/api/v1/goals/{goal['id']}/milestones/{milestone_id}/complete", headers=headers
    )
    api_client.post(
        f"/api/v1/goals/{goal['id']}/milestones/{milestone_id}/complete", headers=headers
    )

    db_session.expire_all()
    assert db_session.get(Goal, uuid.UUID(goal["id"])).progress_percentage == 50.0


def test_a_milestone_of_another_goal_is_not_found(api_client, user_with_token):
    _user, headers = user_with_token("CrossGoal")
    first = create_goal(api_client, headers, title="First", milestones=[{"title": "Mine"}])
    second = create_goal(api_client, headers, title="Second")

    response = api_client.post(
        f"/api/v1/goals/{second['id']}/milestones/{first['milestones'][0]['id']}/complete",
        headers=headers,
    )

    assert response.status_code == 404


def test_another_user_cannot_touch_a_goal_milestone(api_client, db_session, user_with_token):
    _alice, alice_headers = user_with_token("Alice")
    _bob, bob_headers = user_with_token("Bob")
    goal = create_goal(api_client, bob_headers, milestones=[{"title": "Bob's step"}])
    milestone_id = goal["milestones"][0]["id"]

    added = api_client.post(
        f"/api/v1/goals/{goal['id']}/milestones", json={"title": "Injected"}, headers=alice_headers
    )
    completed = api_client.post(
        f"/api/v1/goals/{goal['id']}/milestones/{milestone_id}/complete", headers=alice_headers
    )

    assert added.status_code == 404
    assert completed.status_code == 404
    db_session.expire_all()
    assert count(db_session, GoalMilestone, GoalMilestone.goal_id == uuid.UUID(goal["id"])) == 1
    assert db_session.get(GoalMilestone, uuid.UUID(milestone_id)).status == "pending"


def test_a_goal_never_reports_another_users_milestones(api_client, db_session, user_with_token):
    _alice, alice_headers = user_with_token("Alice")
    _bob, bob_headers = user_with_token("Bob")
    bob_goal = create_goal(api_client, bob_headers, milestones=[{"title": "Bob's step"}])
    alice_goal = create_goal(api_client, alice_headers, milestones=[{"title": "Alice's step"}])

    listed = api_client.get("/api/v1/goals", headers=alice_headers).json()

    assert [goal["id"] for goal in listed] == [alice_goal["id"]]
    assert [item["title"] for goal in listed for item in goal["milestones"]] == ["Alice's step"]
    assert bob_goal["milestones"][0]["id"] not in {
        item["id"] for goal in listed for item in goal["milestones"]
    }


def test_goal_listing_is_ordered_newest_first(api_client, db_session, user_with_token):
    user, headers = user_with_token("Order")
    older = create_goal(api_client, headers, title="Older")
    newer = create_goal(api_client, headers, title="Newer")
    now = datetime.now(UTC)
    db_session.get(Goal, uuid.UUID(older["id"])).created_at = now - timedelta(hours=1)
    db_session.get(Goal, uuid.UUID(newer["id"])).created_at = now
    db_session.commit()

    listed = api_client.get("/api/v1/goals", headers=headers).json()

    assert [goal["id"] for goal in listed] == [newer["id"], older["id"]]
    assert count(db_session, Goal, Goal.user_id == user.id) == 2

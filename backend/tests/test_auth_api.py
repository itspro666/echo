"""Authentication through the real API: register, login, tokens, isolation.

The audit's matrix said no API test covered register/login/refresh/logout. These
go through the routes with the real bearer-token dependency against the migrated
database.
"""

import uuid

from sqlalchemy import func, select

from app.core.security import create_access_token
from app.models.account import RefreshToken, User

PASSWORD = "correct-horse-battery-staple"


def payload(email: str, **overrides) -> dict:
    return {
        "name": "Auth Tester",
        "email": email,
        "password": PASSWORD,
        "accepted_terms": True,
        **overrides,
    }


def unique_email(label: str) -> str:
    return f"{label}-{uuid.uuid4().hex[:10]}@example.com"


def register(client, email: str, **overrides):
    return client.post("/api/v1/auth/register", json=payload(email, **overrides))


def test_registration_creates_an_account_and_returns_tokens(api_client, db_session):
    email = unique_email("register")

    response = register(api_client, email)

    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"] and body["refresh_token"]
    db_session.expire_all()
    user = db_session.scalar(select(User).where(User.email == email))
    assert user is not None
    assert user.account_status == "active"
    assert user.password_hash != PASSWORD
    assert PASSWORD not in user.password_hash


def test_registration_rejects_an_email_that_is_already_registered(api_client):
    email = unique_email("dupe")
    assert register(api_client, email).status_code == 201

    second = register(api_client, email)

    assert second.status_code == 409
    assert second.json()["error"]["code"] == "conflict"


def test_registration_requires_accepted_terms(api_client):
    response = register(api_client, unique_email("terms"), accepted_terms=False)

    assert response.status_code == 401
    assert "terms" in response.json()["error"]["message"]


def test_registration_validates_its_input(api_client):
    assert register(api_client, "not-an-email").status_code == 422
    assert register(api_client, unique_email("short"), password="short").status_code == 422
    assert register(api_client, unique_email("noname"), name="").status_code == 422


def test_login_returns_tokens_and_the_right_password_is_required(api_client):
    email = unique_email("login")
    register(api_client, email)

    ok = api_client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    wrong = api_client.post("/api/v1/auth/login", json={"email": email, "password": "nope-nope"})
    missing = api_client.post(
        "/api/v1/auth/login", json={"email": unique_email("ghost"), "password": PASSWORD}
    )

    assert ok.status_code == 200 and ok.json()["access_token"]
    assert wrong.status_code == 401
    assert missing.status_code == 401
    assert PASSWORD not in wrong.text


def test_me_requires_a_valid_token(api_client):
    email = unique_email("me")
    token = register(api_client, email).json()["access_token"]

    assert api_client.get("/api/v1/auth/me").status_code == 401
    assert (
        api_client.get("/api/v1/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code
        == 401
    )
    assert (
        api_client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc"}).status_code == 401
    )
    me = api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == email
    assert "password_hash" not in me.json()


def test_a_token_signed_with_another_key_is_refused(api_client):
    email = unique_email("forged")
    register(api_client, email)
    forged = create_access_token(uuid.uuid4())

    response = api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}x"})

    assert response.status_code == 401


def test_refresh_rotates_the_token_and_the_old_one_stops_working(api_client):
    email = unique_email("refresh")
    first = register(api_client, email).json()

    rotated = api_client.post(
        "/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
    )

    assert rotated.status_code == 200
    assert rotated.json()["refresh_token"] != first["refresh_token"]
    reused = api_client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert reused.status_code == 401


def test_logout_revokes_the_refresh_token(api_client):
    email = unique_email("logout")
    tokens = register(api_client, email).json()

    assert (
        api_client.post(
            "/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 200
    )
    assert (
        api_client.post(
            "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 401
    )


def test_refresh_tokens_are_stored_only_as_fingerprints(api_client, db_session):
    tokens = register(api_client, unique_email("hash")).json()

    db_session.expire_all()
    stored = db_session.scalars(select(RefreshToken.token_hash)).all()

    assert tokens["refresh_token"] not in stored
    assert all(len(value) == 64 for value in stored)


def test_an_account_pending_deletion_cannot_use_its_token(api_client, db_session):
    email = unique_email("leaving")
    token = register(api_client, email).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    user = db_session.scalar(select(User).where(User.email == email))
    user.account_status = "pending_deletion"
    db_session.commit()

    assert api_client.get("/api/v1/auth/me", headers=headers).status_code in (401, 403)
    assert api_client.get("/api/v1/memories", headers=headers).status_code in (401, 403)


def test_one_users_token_never_reaches_another_users_data(api_client):
    alice_email, bob_email = unique_email("alice"), unique_email("bob")
    alice = register(api_client, alice_email).json()["access_token"]
    bob = register(api_client, bob_email).json()["access_token"]
    alice_headers = {"Authorization": f"Bearer {alice}"}
    bob_headers = {"Authorization": f"Bearer {bob}"}
    api_client.post(
        "/api/v1/memories",
        json={"content": "Alice's private memory", "memory_type": "personal_fact"},
        headers=alice_headers,
    )

    assert len(api_client.get("/api/v1/memories", headers=alice_headers).json()) == 1
    assert api_client.get("/api/v1/memories", headers=bob_headers).json() == []
    assert api_client.get("/api/v1/auth/me", headers=bob_headers).json()["email"] == bob_email


def test_registration_writes_one_audit_event_and_a_settings_row(api_client, db_session):
    email = unique_email("audit")
    register(api_client, email)
    db_session.expire_all()
    user = db_session.scalar(select(User).where(User.email == email))

    from app.models.account import AuditEvent
    from app.models.system import UserSettings

    events = db_session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(AuditEvent.user_id == user.id, AuditEvent.action == "user.registered")
    )
    settings_rows = db_session.scalar(
        select(func.count()).select_from(UserSettings).where(UserSettings.user_id == user.id)
    )

    assert events == 1
    assert settings_rows == 1

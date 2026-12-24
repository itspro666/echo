"""Audit events for account deletion and data export.

Database-backed: the guarantees are transactional (an event exists exactly when
its operation does), so they only mean something against PostgreSQL.
"""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.main import create_app
from app.models.account import AuditEvent, User
from app.models.system import BackgroundJob, DataExportRequest
from app.services import account_service, audit_service, memory_service
from app.workers import tasks


def make_user(session: Session, label: str = "Audited") -> User:
    user = User(
        name=f"{label} User",
        email=f"audit-{uuid.uuid4().hex[:12]}@example.com",
        password_hash="scrypt$placeholder",
    )
    session.add(user)
    session.commit()
    return user


def events(session: Session, action: str | None = None) -> list[AuditEvent]:
    session.expire_all()
    query = select(AuditEvent).order_by(AuditEvent.occurred_at)
    if action is not None:
        query = query.where(AuditEvent.action == action)
    return list(session.scalars(query).all())


def purge_job(session: Session, user: User) -> BackgroundJob:
    session.expire_all()
    job = session.scalar(
        select(BackgroundJob).where(
            BackgroundJob.user_id == user.id,
            BackgroundJob.job_type == account_service.ACCOUNT_PURGE_JOB_TYPE,
        )
    )
    assert job is not None
    return job


@pytest.fixture
def worker(monkeypatch, db_session):
    def factory() -> Session:
        return Session(
            bind=db_session.get_bind(),
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )

    monkeypatch.setattr(tasks, "get_session_factory", lambda: factory)
    return factory


@pytest.fixture
def client(db_session):
    app = create_app()

    def build(user: User):
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=user.id)
        app.dependency_overrides[get_session] = lambda: db_session
        return TestClient(app)

    yield build
    app.dependency_overrides.clear()


# --------------------------------------------------------------------------- #
# Account deletion
# --------------------------------------------------------------------------- #


def test_a_deletion_request_is_audited_against_the_actor(db_session, client):
    user = make_user(db_session)
    user_id = user.id

    response = client(user).delete("/api/v1/settings/account")

    assert response.status_code == 200
    recorded = events(db_session, audit_service.ACCOUNT_DELETION_REQUESTED)
    assert len(recorded) == 1
    event = recorded[0]
    assert event.user_id == user_id
    assert event.resource_type == "user"
    assert event.resource_id == str(user_id)
    assert event.occurred_at is not None
    assert event.metadata_json == {"grace_days": account_service.ACCOUNT_PURGE_GRACE.days}


def test_a_repeated_deletion_request_does_not_repeat_the_event(db_session):
    user = make_user(db_session)

    account_service.request_account_deletion(db_session, user_id=user.id)
    account_service.request_account_deletion(db_session, user_id=user.id)

    assert len(events(db_session, audit_service.ACCOUNT_DELETION_REQUESTED)) == 1


def test_the_purge_records_completion_after_the_delete(db_session, worker):
    user = make_user(db_session)
    user_id = user.id
    account_service.request_account_deletion(db_session, user_id=user_id)
    job_id = purge_job(db_session, user).id

    result = tasks.purge_account(str(job_id))

    assert result["status"] == "completed"
    purged = events(db_session, audit_service.ACCOUNT_PURGED)
    assert len(purged) == 1
    event = purged[0]
    # No human actor: the account is gone and the worker is not a person.
    assert event.user_id is None
    assert event.resource_type == "user"
    assert event.resource_id == str(user_id)
    assert event.metadata_json["actor"] == "system"
    assert event.metadata_json["purge_job_id"] == str(job_id)
    assert event.metadata_json["rows_deleted"] == 1


def test_earlier_events_survive_the_purge_detached_from_the_account(db_session, worker):
    user = make_user(db_session)
    user_id = user.id
    account_service.request_account_deletion(db_session, user_id=user_id)
    job_id = purge_job(db_session, user).id

    tasks.purge_account(str(job_id))

    request_events = events(db_session, audit_service.ACCOUNT_DELETION_REQUESTED)
    assert len(request_events) == 1
    # ON DELETE SET NULL, as before: the trail outlives the account row.
    assert request_events[0].user_id is None
    assert request_events[0].resource_id == str(user_id)
    assert db_session.get(User, user_id) is None


def test_a_failed_purge_is_audited_and_never_claims_completion(db_session, worker, monkeypatch):
    user = make_user(db_session)
    user_id = user.id
    account_service.request_account_deletion(db_session, user_id=user_id)
    job_id = purge_job(db_session, user).id

    def explode(session, *, user_id):
        raise RuntimeError("psycopg password authentication failed for user postgres")

    monkeypatch.setattr(account_service, "purge_account_data", explode)

    assert tasks.purge_account(str(job_id))["status"] == "retry_scheduled"

    assert events(db_session, audit_service.ACCOUNT_PURGED) == []
    failures = events(db_session, audit_service.ACCOUNT_PURGE_FAILED)
    assert len(failures) == 1
    failure = failures[0]
    assert failure.user_id == user_id
    assert failure.metadata_json == {
        "actor": "system",
        "purge_job_id": str(job_id),
        "attempts": 1,
        "error_type": "RuntimeError",
        "terminal": False,
    }
    # The exception message is not in the audit record.
    assert "password authentication failed" not in str(failure.metadata_json)
    assert db_session.get(User, user_id) is not None


def test_a_retried_purge_records_one_completion(db_session, worker, monkeypatch):
    user = make_user(db_session)
    user_id = user.id
    account_service.request_account_deletion(db_session, user_id=user_id)
    job_id = purge_job(db_session, user).id
    real_purge = account_service.purge_account_data
    monkeypatch.setattr(
        account_service,
        "purge_account_data",
        lambda session, *, user_id: (_ for _ in ()).throw(RuntimeError("transient")),
    )
    tasks.purge_account(str(job_id))

    monkeypatch.setattr(account_service, "purge_account_data", real_purge)
    assert tasks.purge_account(str(job_id))["status"] == "completed"
    # A third run finds the job complete and adds nothing.
    assert tasks.purge_account(str(job_id))["status"] == "already_completed"

    assert len(events(db_session, audit_service.ACCOUNT_PURGED)) == 1
    assert len(events(db_session, audit_service.ACCOUNT_PURGE_FAILED)) == 1


def test_the_retry_cap_marks_the_last_failure_terminal(db_session, worker, monkeypatch):
    user = make_user(db_session)
    user_id = user.id
    account_service.request_account_deletion(db_session, user_id=user_id)
    job = purge_job(db_session, user)
    job.attempts = tasks.ACCOUNT_PURGE_MAX_ATTEMPTS - 1
    db_session.commit()
    monkeypatch.setattr(
        account_service,
        "purge_account_data",
        lambda session, *, user_id: (_ for _ in ()).throw(RuntimeError("still broken")),
    )

    tasks.purge_account(str(job.id))

    failures = events(db_session, audit_service.ACCOUNT_PURGE_FAILED)
    assert [event.metadata_json["terminal"] for event in failures] == [True]
    assert events(db_session, audit_service.ACCOUNT_PURGED) == []


def test_another_users_audit_history_is_untouched(db_session, worker):
    victim = make_user(db_session, "Victim")
    neighbour = make_user(db_session, "Neighbour")
    account_service.request_account_deletion(db_session, user_id=neighbour.id)
    account_service.request_account_deletion(db_session, user_id=victim.id)
    job_id = purge_job(db_session, victim).id

    tasks.purge_account(str(job_id))

    neighbour_events = [
        event
        for event in events(db_session)
        if event.user_id == neighbour.id or event.resource_id == str(neighbour.id)
    ]
    assert len(neighbour_events) == 1
    assert neighbour_events[0].action == audit_service.ACCOUNT_DELETION_REQUESTED
    assert neighbour_events[0].user_id == neighbour.id


def test_the_deletion_event_is_part_of_the_operation_transaction(db_session):
    """An event written by the service is not durable on its own."""
    user = make_user(db_session)

    audit_service.record_event(
        db_session,
        action=audit_service.ACCOUNT_DELETION_REQUESTED,
        user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
    )
    db_session.rollback()

    assert events(db_session, audit_service.ACCOUNT_DELETION_REQUESTED) == []


# --------------------------------------------------------------------------- #
# Export requests
# --------------------------------------------------------------------------- #


def test_an_accepted_export_request_is_audited(db_session, client):
    user = make_user(db_session)
    user_id = user.id

    response = client(user).post("/api/v1/settings/export")

    assert response.status_code == 202
    request_row = db_session.scalar(
        select(DataExportRequest).where(DataExportRequest.user_id == user_id)
    )
    recorded = events(db_session, audit_service.EXPORT_REQUESTED)
    assert len(recorded) == 1
    event = recorded[0]
    assert event.user_id == user_id
    assert event.resource_type == "data_export_request"
    assert event.resource_id == str(request_row.id)
    assert event.metadata_json == {"format": "json"}


def test_no_export_event_claims_that_an_archive_exists(db_session, client):
    user = make_user(db_session)

    client(user).post("/api/v1/settings/export")

    actions = {event.action for event in events(db_session)}
    assert actions == {audit_service.EXPORT_REQUESTED}
    # The request itself is still only "requested" — D1 is not this task.
    request_row = db_session.scalar(
        select(DataExportRequest).where(DataExportRequest.user_id == user.id)
    )
    assert request_row.status == "requested"


def test_an_unauthenticated_export_request_records_nothing(db_session):
    before = len(events(db_session))
    app = create_app()
    try:
        response = TestClient(app).post("/api/v1/settings/export")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
    assert len(events(db_session)) == before


def test_each_user_gets_their_own_export_event(db_session, client):
    first = make_user(db_session, "First")
    second = make_user(db_session, "Second")

    client(first).post("/api/v1/settings/export")
    client(second).post("/api/v1/settings/export")

    recorded = events(db_session, audit_service.EXPORT_REQUESTED)
    owners = sorted(str(event.user_id) for event in recorded)
    assert owners == sorted([str(first.id), str(second.id)])
    for event in recorded:
        assert event.resource_id != str(first.id)


# --------------------------------------------------------------------------- #
# Privacy
# --------------------------------------------------------------------------- #


def test_no_audit_event_carries_private_content_or_credentials(db_session, worker, client):
    user = make_user(db_session)
    user_id = user.id
    memory_service.create_memory(
        db_session, user_id=user_id, content="PRIVATE-MEMORY-TEXT", memory_type="personal_fact"
    )
    # A finished export from earlier: a pending one would be reused by the request
    # below instead of creating the new export event this test is about.
    db_session.add(
        DataExportRequest(
            user_id=user_id, status="completed", format="json", requested_at=datetime.now(UTC)
        )
    )
    db_session.commit()
    client(user).post("/api/v1/settings/export")
    account_service.request_account_deletion(db_session, user_id=user_id)
    job_id = purge_job(db_session, user).id
    tasks.purge_account(str(job_id))

    everything = events(db_session)
    assert {event.action for event in everything} == {
        audit_service.EXPORT_REQUESTED,
        audit_service.ACCOUNT_DELETION_REQUESTED,
        audit_service.ACCOUNT_PURGED,
    }
    serialised = " ".join(str(event.metadata_json) for event in everything)
    assert "PRIVATE-MEMORY-TEXT" not in serialised
    assert "scrypt$placeholder" not in serialised
    assert "password" not in serialised.lower()
    assert "token" not in serialised.lower()
    for event in everything:
        assert set(event.metadata_json) <= {
            "format",
            "grace_days",
            "actor",
            "purge_job_id",
            "rows_deleted",
            "attempts",
            "error_type",
            "terminal",
        }


def test_audit_events_keep_their_foreign_key_behaviour(db_session):
    """`user_id` stays nullable with SET NULL, so a purge can still delete a user."""
    user = make_user(db_session)
    audit_service.record_event(db_session, action=audit_service.EXPORT_REQUESTED, user_id=user.id)
    db_session.commit()
    user_id = user.id

    account_service.purge_account_data(db_session, user_id=user_id)
    db_session.commit()

    survivors = events(db_session, audit_service.EXPORT_REQUESTED)
    assert [event.user_id for event in survivors] == [None]
    assert db_session.scalar(select(func.count()).select_from(User)) is not None

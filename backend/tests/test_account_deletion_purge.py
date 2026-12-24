"""Account deletion: the lock is immediate, the purge is durable and complete.

Runs against PostgreSQL, because the purge is a cascading delete and the
scheduling is a unique-keyed outbox row — neither exists anywhere else.
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.main import create_app
from app.models.account import AuditEvent, RefreshToken, User
from app.models.chat import Conversation, Message
from app.models.goals import Goal, GoalMilestone
from app.models.insights import MoodLog
from app.models.memory import Memory, MemoryEntity, MemoryVersion
from app.models.system import BackgroundJob, DataExportRequest, UserSettings
from app.services import account_service, auth_service, memory_service
from app.workers import tasks

PURGE_JOB_TYPE = account_service.ACCOUNT_PURGE_JOB_TYPE


def make_user(session: Session, label: str = "Deleted") -> User:
    user = User(
        name=f"{label} User",
        email=f"purge-{uuid.uuid4().hex[:12]}@example.com",
        password_hash="scrypt$placeholder",
    )
    session.add(user)
    session.commit()
    return user


def seed_account_data(session: Session, user: User) -> None:
    """Give the account one row in every user-owned table."""
    memory = memory_service.create_memory(
        session, user_id=user.id, content="Lives in Bengaluru", memory_type="personal_fact"
    )
    memory_service.update_memory(
        session, user_id=user.id, memory_id=memory.id, changes={"content": "Lives in Pune"}
    )

    conversation = Conversation(user_id=user.id, title="Private chat")
    session.add(conversation)
    session.commit()
    session.add(
        Message(conversation_id=conversation.id, user_id=user.id, role="user", content="hi")
    )
    session.add(MemoryEntity(user_id=user.id, name="Bengaluru", entity_type="place"))

    goal = Goal(user_id=user.id, title="Ship the purge")
    session.add(goal)
    session.commit()
    session.add(
        GoalMilestone(goal_id=goal.id, title="Write the task", created_at=datetime.now(UTC))
    )

    session.add(MoodLog(user_id=user.id, mood_score=4, created_at=datetime.now(UTC)))
    session.add(UserSettings(user_id=user.id))
    session.add(
        DataExportRequest(
            user_id=user.id, status="requested", format="json", requested_at=datetime.now(UTC)
        )
    )
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            issued_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
    )
    session.add(
        AuditEvent(
            user_id=user.id,
            action="user.registered",
            resource_type="user",
            resource_id=str(user.id),
            occurred_at=datetime.now(UTC),
            metadata_json={},
        )
    )
    session.commit()


def purge_job(session: Session, user: User) -> BackgroundJob:
    """The purge job for a user — a seeded memory also queues an embedding job."""
    session.expire_all()
    job = session.scalar(
        select(BackgroundJob).where(
            BackgroundJob.user_id == user.id, BackgroundJob.job_type == PURGE_JOB_TYPE
        )
    )
    assert job is not None, "no account_purge job was queued"
    return job


def count(session: Session, model, *criteria) -> int:
    session.expire_all()
    return int(session.scalar(select(func.count()).select_from(model).where(*criteria)) or 0)


@pytest.fixture
def worker(monkeypatch, db_session):
    """Run worker tasks on their own session over the same connection."""

    def factory() -> Session:
        return Session(
            bind=db_session.get_bind(),
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )

    monkeypatch.setattr(tasks, "get_session_factory", lambda: factory)
    return factory


# --------------------------------------------------------------------------- #
# The request
# --------------------------------------------------------------------------- #


def test_requesting_deletion_locks_the_account_and_records_one_purge_job(db_session):
    user = make_user(db_session)

    account_service.request_account_deletion(db_session, user_id=user.id)

    stored = db_session.get(User, user.id)
    assert stored is not None
    assert stored.account_status == "pending_deletion"
    assert stored.deleted_at is not None

    jobs = db_session.scalars(
        select(BackgroundJob).where(
            BackgroundJob.user_id == user.id, BackgroundJob.job_type == PURGE_JOB_TYPE
        )
    ).all()
    assert len(jobs) == 1
    job = jobs[0]
    assert job.job_type == PURGE_JOB_TYPE
    assert job.status == "queued"
    assert job.attempts == 0
    assert job.payload == {"user_id": str(user.id)}
    assert job.dedupe_key == f"{PURGE_JOB_TYPE}:{user.id}"
    assert job.available_at >= datetime.now(UTC) + account_service.ACCOUNT_PURGE_GRACE - timedelta(
        minutes=1
    )


def test_a_repeated_request_does_not_duplicate_the_job_or_move_the_timestamp(db_session):
    user = make_user(db_session)

    account_service.request_account_deletion(db_session, user_id=user.id)
    first_deleted_at = db_session.get(User, user.id).deleted_at
    account_service.request_account_deletion(db_session, user_id=user.id)

    assert (
        count(
            db_session,
            BackgroundJob,
            BackgroundJob.user_id == user.id,
            BackgroundJob.job_type == PURGE_JOB_TYPE,
        )
        == 1
    )
    assert db_session.get(User, user.id).deleted_at == first_deleted_at


def test_the_route_locks_the_account_and_queues_the_purge_without_changing_its_response(
    db_session,
):
    user = make_user(db_session)
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=user.id)
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        response = TestClient(app).delete("/api/v1/settings/account")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"message": "account scheduled for deletion"}
    assert db_session.get(User, user.id).account_status == "pending_deletion"
    assert (
        count(
            db_session,
            BackgroundJob,
            BackgroundJob.user_id == user.id,
            BackgroundJob.job_type == PURGE_JOB_TYPE,
        )
        == 1
    )


def test_a_deletion_request_only_affects_the_caller(db_session):
    first = make_user(db_session, "First")
    second = make_user(db_session, "Second")
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=first.id)
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        TestClient(app).delete("/api/v1/settings/account")
    finally:
        app.dependency_overrides.clear()

    assert db_session.get(User, first.id).account_status == "pending_deletion"
    assert db_session.get(User, second.id).account_status == "active"
    assert (
        count(
            db_session,
            BackgroundJob,
            BackgroundJob.user_id == second.id,
            BackgroundJob.job_type == PURGE_JOB_TYPE,
        )
        == 0
    )


def test_deletion_requires_authentication(db_session):
    app = create_app()
    try:
        response = TestClient(app).delete("/api/v1/settings/account")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401


def test_the_locked_account_can_no_longer_log_in(db_session):
    user = make_user(db_session)
    user.password_hash = auth_service.hash_password("correct horse battery staple")
    db_session.commit()

    account_service.request_account_deletion(db_session, user_id=user.id)

    with pytest.raises(Exception):  # noqa: B017 - the service raises its own auth error
        auth_service.authenticate(
            db_session, email=user.email, password="correct horse battery staple"
        )


# --------------------------------------------------------------------------- #
# The purge
# --------------------------------------------------------------------------- #


def test_the_purge_removes_every_row_the_account_owns(db_session, worker):
    user = make_user(db_session)
    user_id = user.id
    seed_account_data(db_session, user)
    account_service.request_account_deletion(db_session, user_id=user_id)
    job_id = purge_job(db_session, user).id
    assert count(db_session, Memory, Memory.user_id == user_id) > 0

    result = tasks.purge_account(str(job_id))

    assert result["status"] == "completed"
    assert result["users"] == 1
    for model in (
        Memory,
        MemoryVersion,
        MemoryEntity,
        Conversation,
        Message,
        Goal,
        GoalMilestone,
        MoodLog,
        UserSettings,
        DataExportRequest,
        RefreshToken,
    ):
        assert count(db_session, model) == 0, f"{model.__tablename__} rows survived the purge"
    assert count(db_session, User, User.id == user_id) == 0

    # The audit trail is kept, detached from the account it describes.
    audits = db_session.scalars(select(AuditEvent)).all()
    # Every audit row outlives the account, detached from it. The seeded
    # registration event is still there, alongside the purge event added later.
    assert {event.user_id for event in audits} == {None}
    assert "user.registered" in {event.action for event in audits}

    # The job record survives the cascade and says what happened.
    db_session.expire_all()
    job = db_session.get(BackgroundJob, job_id)
    assert job is not None
    assert job.status == "completed"
    assert job.finished_at is not None
    assert job.user_id is None


def test_another_users_data_is_untouched(db_session, worker):
    victim = make_user(db_session, "Victim")
    victim_id = victim.id
    neighbour = make_user(db_session, "Neighbour")
    neighbour_id = neighbour.id
    seed_account_data(db_session, victim)
    seed_account_data(db_session, neighbour)
    account_service.request_account_deletion(db_session, user_id=victim.id)
    job_id = purge_job(db_session, victim).id

    tasks.purge_account(str(job_id))

    assert count(db_session, User, User.id == victim_id) == 0
    assert count(db_session, User, User.id == neighbour_id) == 1
    assert count(db_session, Memory, Memory.user_id == neighbour_id) == 1
    assert count(db_session, Message, Message.user_id == neighbour_id) == 1
    assert count(db_session, Goal, Goal.user_id == neighbour_id) == 1
    assert count(db_session, MoodLog, MoodLog.user_id == neighbour_id) == 1
    assert db_session.get(User, neighbour_id).account_status == "active"


def test_running_the_purge_twice_is_safe(db_session, worker):
    user = make_user(db_session)
    user_id = user.id
    seed_account_data(db_session, user)
    account_service.request_account_deletion(db_session, user_id=user_id)
    job_id = purge_job(db_session, user).id

    first = tasks.purge_account(str(job_id))
    second = tasks.purge_account(str(job_id))

    assert first["status"] == "completed"
    assert second["status"] == "already_completed"
    assert count(db_session, User, User.id == user_id) == 0


def test_a_missing_job_is_reported_not_crashed(db_session, worker):
    assert tasks.purge_account(str(uuid.uuid4())) == {"status": "not_found"}


def test_a_malformed_job_id_is_rejected(db_session, worker):
    assert tasks.purge_account("not-a-uuid") == {"status": "invalid_request"}


def test_a_job_with_a_bad_payload_fails_without_touching_the_account(db_session, worker):
    user = make_user(db_session)
    account_service.request_account_deletion(db_session, user_id=user.id)
    job = purge_job(db_session, user)
    job.payload = {"user_id": "not-a-uuid"}
    db_session.commit()

    result = tasks.purge_account(str(job.id))

    assert result["status"] == "failed"
    db_session.expire_all()
    stored = db_session.get(BackgroundJob, job.id)
    assert stored.status == "failed"
    assert stored.last_error == "invalid_account_purge_payload"
    assert count(db_session, User, User.id == user.id) == 1


def test_a_job_whose_owner_disagrees_with_its_payload_is_refused(db_session, worker):
    user = make_user(db_session)
    stranger = make_user(db_session, "Stranger")
    account_service.request_account_deletion(db_session, user_id=user.id)
    job = purge_job(db_session, user)
    job.payload = {"user_id": str(stranger.id)}
    db_session.commit()

    result = tasks.purge_account(str(job.id))

    assert result == {"status": "failed", "reason": "owner_mismatch"}
    assert count(db_session, User, User.id == user.id) == 1
    assert count(db_session, User, User.id == stranger.id) == 1


# --------------------------------------------------------------------------- #
# Failure handling
# --------------------------------------------------------------------------- #


def test_a_failed_purge_is_never_recorded_as_completed(db_session, worker, monkeypatch):
    user = make_user(db_session)
    user_id = user.id
    seed_account_data(db_session, user)
    account_service.request_account_deletion(db_session, user_id=user_id)
    job_id = purge_job(db_session, user).id

    def explode(session, *, user_id):
        raise RuntimeError("database said no")

    monkeypatch.setattr(account_service, "purge_account_data", explode)

    result = tasks.purge_account(str(job_id))

    assert result["status"] == "retry_scheduled"
    db_session.expire_all()
    job = db_session.get(BackgroundJob, job_id)
    assert job.status == "queued"
    assert job.finished_at is None
    assert job.attempts == 1
    assert job.last_error == "account_purge_failed:RuntimeError"
    assert job.available_at > datetime.now(UTC)
    # Nothing was lost: the account and its data are intact.
    assert count(db_session, User, User.id == user_id) == 1
    assert count(db_session, Memory, Memory.user_id == user_id) == 1


def test_a_retried_purge_succeeds_once_the_fault_clears(db_session, worker, monkeypatch):
    user = make_user(db_session)
    user_id = user.id
    seed_account_data(db_session, user)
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
    result = tasks.purge_account(str(job_id))

    assert result["status"] == "completed"
    assert count(db_session, User, User.id == user_id) == 0


def test_retries_stop_after_the_cap_and_the_job_is_marked_failed(db_session, worker, monkeypatch):
    user = make_user(db_session)
    account_service.request_account_deletion(db_session, user_id=user.id)
    job = purge_job(db_session, user)
    job.attempts = tasks.ACCOUNT_PURGE_MAX_ATTEMPTS - 1
    db_session.commit()

    monkeypatch.setattr(
        account_service,
        "purge_account_data",
        lambda session, *, user_id: (_ for _ in ()).throw(RuntimeError("still broken")),
    )
    tasks.purge_account(str(job.id))

    db_session.expire_all()
    stored = db_session.get(BackgroundJob, job.id)
    assert stored.status == "failed"
    assert stored.finished_at is not None
    assert stored.attempts == tasks.ACCOUNT_PURGE_MAX_ATTEMPTS
    assert count(db_session, User, User.id == user.id) == 1


# --------------------------------------------------------------------------- #
# Dispatch
# --------------------------------------------------------------------------- #


def test_the_dispatcher_publishes_due_purges_only(db_session, worker, monkeypatch):
    due_user = make_user(db_session, "Due")
    waiting_user = make_user(db_session, "Waiting")
    for user in (due_user, waiting_user):
        account_service.request_account_deletion(db_session, user_id=user.id)
    due_job = purge_job(db_session, due_user)
    due_job.available_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()

    published: list[str] = []
    monkeypatch.setattr(
        tasks.purge_account, "apply_async", lambda args, queue: published.append(args[0])
    )

    result = tasks.dispatch_account_purge_outbox()

    assert published == [str(due_job.id)]
    assert result == {"status": "dispatched", "claimed": 1, "published": 1}
    db_session.expire_all()
    assert db_session.get(BackgroundJob, due_job.id).status == "dispatching"
    waiting_job = purge_job(db_session, waiting_user)
    assert waiting_job.status == "queued"


def test_the_dispatcher_does_not_publish_a_job_twice(db_session, worker, monkeypatch):
    user = make_user(db_session)
    account_service.request_account_deletion(db_session, user_id=user.id)
    job = purge_job(db_session, user)
    job.available_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    published: list[str] = []
    monkeypatch.setattr(
        tasks.purge_account, "apply_async", lambda args, queue: published.append(args[0])
    )

    tasks.dispatch_account_purge_outbox()
    tasks.dispatch_account_purge_outbox()

    assert published == [str(job.id)]


def test_the_dispatcher_recovers_a_job_abandoned_by_a_crashed_worker(
    db_session, worker, monkeypatch
):
    user = make_user(db_session)
    account_service.request_account_deletion(db_session, user_id=user.id)
    job = purge_job(db_session, user)
    job.status = "processing"
    job.locked_at = datetime.now(UTC) - timedelta(hours=1)
    job.attempts = 1
    db_session.commit()
    published: list[str] = []
    monkeypatch.setattr(
        tasks.purge_account, "apply_async", lambda args, queue: published.append(args[0])
    )

    tasks.dispatch_account_purge_outbox()

    assert published == [str(job.id)]


def test_the_purge_tasks_are_registered_with_the_worker():
    from app.workers.celery_app import celery

    assert "app.workers.tasks.purge_account" in celery.tasks
    assert "app.workers.tasks.dispatch_account_purge_outbox" in celery.tasks
    assert (
        celery.conf.beat_schedule["dispatch-account-purge-outbox"]["task"]
        == "app.workers.tasks.dispatch_account_purge_outbox"
    )
    assert celery.conf.task_routes["app.workers.tasks.purge_account"] == {"queue": "memory"}

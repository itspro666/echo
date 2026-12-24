"""The export lifecycle, end to end, against PostgreSQL and real files on disk.

Request -> durable row -> dispatch -> worker builds a ZIP -> private storage ->
owner-only download -> expiry or account purge. Nothing is mocked except the
broker publish and, in the failure tests, one storage call.
"""

import io
import json
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.account import AuditEvent, RefreshToken, User
from app.models.chat import Conversation, Message
from app.models.goals import Goal, GoalMilestone
from app.models.insights import MoodLog
from app.models.memory import MemoryEntity, MemoryRelationship
from app.models.system import BackgroundJob, DataExportRequest, UserSettings
from app.services import (
    account_service,
    audit_service,
    export_service,
    export_storage,
    memory_service,
)
from app.workers import tasks

SECRET_NOTE = "SECRET-MOOD-NOTE-9f3a"
SECRET_MEMORY = "SECRET-MEMORY-CONTENT-4b1c"


@pytest.fixture
def storage_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "export_storage_dir", str(tmp_path / "exports"))
    return tmp_path / "exports"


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


def seed_account(session: Session, user: User, *, marker: str = "A") -> None:
    """One row in every exported domain, plus secrets that must never be exported."""
    memory = memory_service.create_memory(
        session,
        user_id=user.id,
        content=f"{SECRET_MEMORY} {marker} — café ☕ 日本語",
        memory_type="personal_fact",
    )
    memory_service.update_memory(
        session, user_id=user.id, memory_id=memory.id, changes={"content": f"updated {marker}"}
    )
    entity = MemoryEntity(user_id=user.id, name=f"Entity {marker}", entity_type="topic")
    session.add(entity)
    session.flush()
    other = MemoryEntity(user_id=user.id, name=f"Other {marker}", entity_type="place")
    session.add(other)
    session.flush()
    session.add(
        MemoryRelationship(
            user_id=user.id,
            source_entity_id=entity.id,
            target_entity_id=other.id,
            relationship_type="related_to",
            confidence_score=0.5,
            created_at=datetime.now(UTC),
        )
    )
    conversation = Conversation(user_id=user.id, title=f"Chat {marker}")
    session.add(conversation)
    session.flush()
    session.add(
        Message(
            conversation_id=conversation.id,
            user_id=user.id,
            role="user",
            content=f"message {marker}",
        )
    )
    goal = Goal(user_id=user.id, title=f"Goal {marker}")
    session.add(goal)
    session.flush()
    session.add(
        GoalMilestone(goal_id=goal.id, title=f"Milestone {marker}", created_at=datetime.now(UTC))
    )
    session.add(
        MoodLog(
            user_id=user.id,
            mood_score=4,
            emotion_label="calm",
            user_note=f"{SECRET_NOTE} {marker}",
            created_at=datetime.now(UTC),
        )
    )
    session.add(UserSettings(user_id=user.id))
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            issued_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
    )
    session.commit()


def request_export(client, headers):
    response = client.post("/api/v1/settings/export", headers=headers)
    assert response.status_code == 202, response.text
    return response


def export_row(session: Session, user: User) -> DataExportRequest:
    session.expire_all()
    row = session.scalar(
        select(DataExportRequest)
        .where(DataExportRequest.user_id == user.id)
        .order_by(DataExportRequest.requested_at.desc())
    )
    assert row is not None
    return row


def events(session: Session, action: str) -> list[AuditEvent]:
    session.expire_all()
    return list(session.scalars(select(AuditEvent).where(AuditEvent.action == action)).all())


def archive_files(data: bytes) -> dict[str, object]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {
            name: json.loads(archive.read(name))
            for name in archive.namelist()
            if name.endswith(".json")
        }


# --------------------------------------------------------------------------- #
# A. Request lifecycle
# --------------------------------------------------------------------------- #


def test_an_authenticated_user_can_request_an_export(
    api_client, db_session, user_with_token, storage_dir
):
    user, headers = user_with_token("Requester")

    response = request_export(api_client, headers)

    row = export_row(db_session, user)
    assert response.json() == {"message": f"export requested ({row.id})"}
    assert row.status == "requested"
    assert row.format == "json"
    assert row.storage_key is None
    assert row.attempts == 0
    # Nothing has been built yet: a 202 is not a finished export.
    assert not storage_dir.exists() or list(storage_dir.iterdir()) == []
    recorded = events(db_session, audit_service.EXPORT_REQUESTED)
    assert len(recorded) == 1
    assert recorded[0].user_id == user.id
    assert recorded[0].resource_id == str(row.id)


def test_an_unauthenticated_request_is_rejected(api_client, db_session):
    assert api_client.post("/api/v1/settings/export").status_code == 401
    db_session.expire_all()
    assert db_session.scalars(select(DataExportRequest)).all() == []


def test_a_repeated_request_reuses_the_pending_export(
    api_client, db_session, user_with_token, storage_dir
):
    user, headers = user_with_token("Repeat")

    first = request_export(api_client, headers).json()["message"]
    second = request_export(api_client, headers).json()["message"]

    db_session.expire_all()
    rows = db_session.scalars(select(DataExportRequest)).all()
    assert len(rows) == 1
    assert first == second
    assert len(events(db_session, audit_service.EXPORT_REQUESTED)) == 1
    assert user is not None


def test_an_account_pending_deletion_cannot_request_an_export(
    api_client, db_session, user_with_token, storage_dir
):
    user, headers = user_with_token("Leaving")
    account_service.request_account_deletion(db_session, user_id=user.id)

    response = api_client.post("/api/v1/settings/export", headers=headers)

    # The bearer token no longer resolves to an active account, so the request is
    # refused before any export row exists.
    assert response.status_code == 401
    assert db_session.scalars(select(DataExportRequest)).all() == []


def test_the_dispatcher_publishes_a_waiting_export(
    api_client, db_session, user_with_token, storage_dir, worker, monkeypatch
):
    user, headers = user_with_token("Dispatched")
    request_export(api_client, headers)
    row = export_row(db_session, user)
    published: list[str] = []
    monkeypatch.setattr(
        tasks.build_user_export, "apply_async", lambda args, queue: published.append(args[0])
    )

    result = tasks.dispatch_user_export_outbox()

    assert published == [str(row.id)]
    assert result == {"status": "dispatched", "claimed": 1, "published": 1}
    db_session.expire_all()
    claimed = db_session.get(DataExportRequest, row.id)
    assert claimed.started_at is not None


def test_the_dispatcher_does_not_publish_the_same_export_twice(
    api_client, db_session, user_with_token, storage_dir, worker, monkeypatch
):
    _user, headers = user_with_token("Once")
    request_export(api_client, headers)
    published: list[str] = []
    monkeypatch.setattr(
        tasks.build_user_export, "apply_async", lambda args, queue: published.append(args[0])
    )

    tasks.dispatch_user_export_outbox()
    tasks.dispatch_user_export_outbox()

    assert len(published) == 1


def test_the_dispatcher_recovers_a_request_abandoned_mid_processing(
    api_client, db_session, user_with_token, storage_dir, worker, monkeypatch
):
    user, headers = user_with_token("Abandoned")
    request_export(api_client, headers)
    row = export_row(db_session, user)
    row.status = "processing"
    row.started_at = datetime.now(UTC) - timedelta(hours=1)
    row.attempts = 1
    db_session.commit()
    published: list[str] = []
    monkeypatch.setattr(
        tasks.build_user_export, "apply_async", lambda args, queue: published.append(args[0])
    )

    tasks.dispatch_user_export_outbox()

    assert published == [str(row.id)]


# --------------------------------------------------------------------------- #
# B. Archive generation
# --------------------------------------------------------------------------- #


def test_the_worker_builds_stores_and_completes_an_export(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Builder")
    seed_account(db_session, user)
    request_export(api_client, headers)
    row = export_row(db_session, user)

    result = tasks.build_user_export(str(row.id))

    assert result["status"] == "completed"
    db_session.expire_all()
    done = db_session.get(DataExportRequest, row.id)
    assert done.status == "completed"
    assert done.completed_at is not None
    assert done.expires_at == done.completed_at + timedelta(days=settings.export_expiry_days)
    assert done.started_at is None
    assert done.storage_key == f"{row.id}.zip"
    path = storage_dir / f"{row.id}.zip"
    assert path.is_file()
    assert done.archive_size_bytes == path.stat().st_size
    assert done.attempts == 1
    assert done.failure_reason is None
    completed = events(db_session, audit_service.EXPORT_COMPLETED)
    assert len(completed) == 1
    assert completed[0].user_id is None
    assert completed[0].metadata_json["actor"] == "system"
    assert completed[0].resource_id == str(row.id)


def test_the_archive_is_a_valid_zip_with_a_manifest(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Manifest")
    seed_account(db_session, user)
    request_export(api_client, headers)
    row = export_row(db_session, user)
    tasks.build_user_export(str(row.id))

    files = archive_files((storage_dir / f"{row.id}.zip").read_bytes())

    assert set(export_service.REQUIRED_FILES) <= set(files)
    manifest = files["manifest.json"]
    assert manifest["format"] == export_service.EXPORT_FORMAT
    assert manifest["version"] == export_service.EXPORT_VERSION
    assert manifest["user_id"] == str(user.id)
    assert manifest["files"] == sorted(set(export_service.REQUIRED_FILES) - {"manifest.json"})
    assert manifest["counts"]["memories"] == 1
    assert manifest["counts"]["goals"] == 1
    assert datetime.fromisoformat(manifest["generated_at"]).tzinfo is not None


def test_the_archive_holds_the_users_data_and_no_secrets(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Contents")
    seed_account(db_session, user)
    request_export(api_client, headers)
    row = export_row(db_session, user)
    tasks.build_user_export(str(row.id))

    data = (storage_dir / f"{row.id}.zip").read_bytes()
    files = archive_files(data)

    assert files["profile.json"]["email"] == user.email
    assert "password_hash" not in files["profile.json"]
    assert files["memories.json"][0]["content"] == "updated A"
    assert files["memory_versions.json"][0]["content"].startswith(SECRET_MEMORY)
    assert files["memory_versions.json"][0]["memory_id"] == files["memories.json"][0]["id"]
    assert len(files["memory_versions.json"]) == 2
    assert files["entities.json"][0]["name"].startswith("Entity")
    assert files["relationships.json"][0]["relationship_type"] == "related_to"
    assert files["conversations.json"][0]["title"].startswith("Chat")
    assert files["messages.json"][0]["content"].startswith("message")
    assert files["goals.json"][0]["milestones"][0]["title"].startswith("Milestone")
    assert files["mood.json"][0]["user_note"].startswith(SECRET_NOTE)
    assert files["settings.json"]["memory_enabled"] is True

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        raw = b"".join(archive.read(name) for name in archive.namelist()).decode("utf-8")
    assert "password_hash" not in raw
    assert "scrypt$placeholder" not in raw
    assert "token_hash" not in raw
    assert "audit" not in raw.lower()
    assert "background_jobs" not in raw


def test_unicode_and_special_characters_survive_the_round_trip(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Unicode")
    memory_service.create_memory(
        db_session,
        user_id=user.id,
        content='café ☕ 日本語 "quoted" \\ backslash\nnewline',
        memory_type="personal_fact",
    )
    request_export(api_client, headers)
    row = export_row(db_session, user)
    tasks.build_user_export(str(row.id))

    files = archive_files((storage_dir / f"{row.id}.zip").read_bytes())

    assert files["memories.json"][0]["content"] == 'café ☕ 日本語 "quoted" \\ backslash\nnewline'


def test_datetimes_and_uuids_are_serialised_as_iso_strings_and_strings(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Types")
    memory_service.create_memory(
        db_session, user_id=user.id, content="typed", memory_type="personal_fact"
    )
    request_export(api_client, headers)
    row = export_row(db_session, user)
    tasks.build_user_export(str(row.id))

    files = archive_files((storage_dir / f"{row.id}.zip").read_bytes())
    memory = files["memories.json"][0]

    assert isinstance(memory["id"], str)
    uuid.UUID(memory["id"])
    assert memory["created_at"].endswith("+00:00")
    assert datetime.fromisoformat(memory["created_at"]).tzinfo is not None


def test_an_account_with_no_data_exports_empty_domains(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Empty")
    request_export(api_client, headers)
    row = export_row(db_session, user)

    assert tasks.build_user_export(str(row.id))["status"] == "completed"

    files = archive_files((storage_dir / f"{row.id}.zip").read_bytes())
    assert set(export_service.REQUIRED_FILES) <= set(files)
    assert files["memories.json"] == []
    assert files["mood.json"] == []
    assert files["manifest.json"]["counts"]["memories"] == 0


def test_running_the_worker_twice_is_safe(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Twice")
    seed_account(db_session, user)
    request_export(api_client, headers)
    row = export_row(db_session, user)

    first = tasks.build_user_export(str(row.id))
    second = tasks.build_user_export(str(row.id))

    assert first["status"] == "completed"
    assert second["status"] == "already_completed"
    assert len(list(storage_dir.iterdir())) == 1
    assert len(events(db_session, audit_service.EXPORT_COMPLETED)) == 1


def test_a_missing_or_malformed_request_is_handled(worker, storage_dir):
    assert tasks.build_user_export(str(uuid.uuid4())) == {"status": "not_found"}
    assert tasks.build_user_export("not-a-uuid") == {"status": "invalid_request"}


# --------------------------------------------------------------------------- #
# C. Data isolation and privacy
# --------------------------------------------------------------------------- #


def test_the_archive_contains_only_the_requesting_users_data(
    api_client, db_session, user_with_token, storage_dir, worker
):
    alice, alice_headers = user_with_token("Alice")
    bob, bob_headers = user_with_token("Bob")
    seed_account(db_session, alice, marker="ALICE")
    seed_account(db_session, bob, marker="BOB")
    request_export(api_client, alice_headers)
    row = export_row(db_session, alice)
    tasks.build_user_export(str(row.id))

    with zipfile.ZipFile(io.BytesIO((storage_dir / f"{row.id}.zip").read_bytes())) as archive:
        raw = b"".join(archive.read(name) for name in archive.namelist()).decode("utf-8")

    assert "ALICE" in raw
    assert "BOB" not in raw
    assert bob.email not in raw
    assert str(bob.id) not in raw


def test_a_client_supplied_user_id_cannot_widen_the_scope(
    api_client, db_session, user_with_token, storage_dir, worker
):
    alice, alice_headers = user_with_token("Alice")
    bob, _bob_headers = user_with_token("Bob")
    seed_account(db_session, alice, marker="ALICE")
    seed_account(db_session, bob, marker="BOB")

    response = api_client.post(
        "/api/v1/settings/export", json={"user_id": str(bob.id)}, headers=alice_headers
    )
    assert response.status_code == 202
    row = export_row(db_session, alice)
    tasks.build_user_export(str(row.id))

    files = archive_files((storage_dir / f"{row.id}.zip").read_bytes())
    assert files["manifest.json"]["user_id"] == str(alice.id)
    assert all("BOB" not in json.dumps(domain) for domain in files.values())


def test_no_other_users_export_is_written_into_this_archive(
    api_client, db_session, user_with_token, storage_dir, worker
):
    alice, alice_headers = user_with_token("Alice")
    bob, bob_headers = user_with_token("Bob")
    seed_account(db_session, alice, marker="ALICE")
    seed_account(db_session, bob, marker="BOB")
    request_export(api_client, alice_headers)
    request_export(api_client, bob_headers)

    for user in (alice, bob):
        tasks.build_user_export(str(export_row(db_session, user).id))

    assert len(list(storage_dir.iterdir())) == 2
    alice_files = archive_files(
        (storage_dir / f"{export_row(db_session, alice).id}.zip").read_bytes()
    )
    assert all("BOB" not in json.dumps(domain) for domain in alice_files.values())


# --------------------------------------------------------------------------- #
# D. Download security
# --------------------------------------------------------------------------- #


def completed_export(api_client, db_session, worker, user, headers):
    request_export(api_client, headers)
    row = export_row(db_session, user)
    tasks.build_user_export(str(row.id))
    # The worker writes through its own session; drop this session's cached copy
    # so the next request reads what the worker committed.
    db_session.expire_all()
    return row


def test_the_owner_can_download_a_completed_export(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Downloader")
    seed_account(db_session, user)
    row = completed_export(api_client, db_session, worker, user, headers)

    response = api_client.get(f"/api/v1/settings/export/{row.id}/download", headers=headers)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert f"echo-export-{row.completed_at.date().isoformat()}.zip" in disposition
    assert response.content == (storage_dir / f"{row.id}.zip").read_bytes()
    assert str(storage_dir) not in response.headers.get("content-disposition", "")


def test_another_user_cannot_download_it(
    api_client, db_session, user_with_token, storage_dir, worker
):
    alice, alice_headers = user_with_token("Alice")
    _bob, bob_headers = user_with_token("Bob")
    seed_account(db_session, alice)
    row = completed_export(api_client, db_session, worker, alice, alice_headers)

    response = api_client.get(f"/api/v1/settings/export/{row.id}/download", headers=bob_headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert "ALICE" not in response.text


def test_a_guessed_identifier_returns_not_found(api_client, user_with_token, storage_dir, worker):
    _user, headers = user_with_token("Guesser")

    assert (
        api_client.get(
            f"/api/v1/settings/export/{uuid.uuid4()}/download", headers=headers
        ).status_code
        == 404
    )


def test_download_requires_authentication(api_client, user_with_token, storage_dir, worker):
    _user, headers = user_with_token("Anonymous")

    assert api_client.get(f"/api/v1/settings/export/{uuid.uuid4()}/download").status_code == 401


def test_an_unfinished_export_cannot_be_downloaded(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Pending")
    request_export(api_client, headers)
    row = export_row(db_session, user)

    response = api_client.get(f"/api/v1/settings/export/{row.id}/download", headers=headers)

    assert response.status_code == 409
    assert "still being prepared" in response.json()["error"]["message"]


def test_a_failed_export_cannot_be_downloaded(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Failed")
    request_export(api_client, headers)
    row = export_row(db_session, user)
    row.status = "failed"
    row.failure_reason = "ExportStorageError"
    db_session.commit()

    response = api_client.get(f"/api/v1/settings/export/{row.id}/download", headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["message"] == "export failed"


def test_an_expired_export_cannot_be_downloaded(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Expired")
    seed_account(db_session, user)
    row = completed_export(api_client, db_session, worker, user, headers)
    db_session.expire_all()
    stored = db_session.get(DataExportRequest, row.id)
    stored.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()

    response = api_client.get(f"/api/v1/settings/export/{row.id}/download", headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["message"] == "export has expired"


def test_a_missing_archive_file_is_a_safe_not_found(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Missing")
    seed_account(db_session, user)
    row = completed_export(api_client, db_session, worker, user, headers)
    (storage_dir / f"{row.id}.zip").unlink()
    db_session.expire_all()

    response = api_client.get(f"/api/v1/settings/export/{row.id}/download", headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["message"] == "export archive is not available"
    assert str(storage_dir) not in response.text


# --------------------------------------------------------------------------- #
# E. Failure and retry
# --------------------------------------------------------------------------- #


def test_a_failed_build_is_recorded_and_the_request_is_queued_again(
    api_client, db_session, user_with_token, storage_dir, worker, monkeypatch
):
    user, headers = user_with_token("Failing")
    seed_account(db_session, user)
    request_export(api_client, headers)
    row = export_row(db_session, user)
    real_save = export_storage.save
    monkeypatch.setattr(
        export_storage,
        "save",
        lambda key, data: (_ for _ in ()).throw(export_storage.ExportStorageError("disk full")),
    )

    result = tasks.build_user_export(str(row.id))

    assert result == {"status": "failed", "retry": True}
    db_session.expire_all()
    stored = db_session.get(DataExportRequest, row.id)
    assert stored.status == "requested"
    assert stored.failure_reason == "ExportStorageError"
    assert stored.completed_at is None
    assert stored.storage_key is None
    assert stored.attempts == 1
    assert events(db_session, audit_service.EXPORT_COMPLETED) == []
    failed = events(db_session, audit_service.EXPORT_FAILED)
    assert len(failed) == 1
    assert failed[0].metadata_json["error_type"] == "ExportStorageError"
    assert failed[0].metadata_json["terminal"] is False

    monkeypatch.setattr(export_storage, "save", real_save)
    assert tasks.build_user_export(str(row.id))["status"] == "completed"
    assert len(events(db_session, audit_service.EXPORT_COMPLETED)) == 1


def test_retries_stop_after_the_cap(
    api_client, db_session, user_with_token, storage_dir, worker, monkeypatch
):
    user, headers = user_with_token("Capped")
    request_export(api_client, headers)
    row = export_row(db_session, user)
    row.attempts = tasks.EXPORT_MAX_ATTEMPTS - 1
    db_session.commit()
    monkeypatch.setattr(
        export_storage,
        "save",
        lambda key, data: (_ for _ in ()).throw(export_storage.ExportStorageError("disk full")),
    )

    tasks.build_user_export(str(row.id))

    db_session.expire_all()
    stored = db_session.get(DataExportRequest, row.id)
    assert stored.status == "failed"
    assert stored.attempts == tasks.EXPORT_MAX_ATTEMPTS
    assert events(db_session, audit_service.EXPORT_FAILED)[0].metadata_json["terminal"] is True
    assert events(db_session, audit_service.EXPORT_COMPLETED) == []


def test_an_inactive_account_is_not_retried(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Inactive")
    seed_account(db_session, user)
    request_export(api_client, headers)
    row = export_row(db_session, user)
    user.account_status = "pending_deletion"
    db_session.commit()

    result = tasks.build_user_export(str(row.id))

    assert result == {"status": "failed", "reason": "account_not_active"}
    db_session.expire_all()
    stored = db_session.get(DataExportRequest, row.id)
    assert stored.status == "failed"
    assert stored.attempts == 0
    assert not storage_dir.exists() or list(storage_dir.iterdir()) == []
    assert events(db_session, audit_service.EXPORT_COMPLETED) == []


def test_a_failed_write_leaves_no_partial_file_behind(
    api_client, db_session, user_with_token, storage_dir, worker, monkeypatch
):
    user, headers = user_with_token("Partial")
    seed_account(db_session, user)
    request_export(api_client, headers)
    row = export_row(db_session, user)

    def explode(self, data):  # noqa: ANN001, ANN202 - replaces os.replace for this test
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", explode)

    tasks.build_user_export(str(row.id))

    leftovers = list(storage_dir.iterdir()) if storage_dir.exists() else []
    assert leftovers == []


# --------------------------------------------------------------------------- #
# F. Expiration and account deletion
# --------------------------------------------------------------------------- #


def test_expiry_marks_the_export_and_removes_its_archive(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Expiring")
    seed_account(db_session, user)
    row = completed_export(api_client, db_session, worker, user, headers)
    stored = db_session.get(DataExportRequest, row.id)
    stored.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()

    result = tasks.purge_expired_exports()

    assert result == {"status": "expired", "count": 1}
    db_session.expire_all()
    expired = db_session.get(DataExportRequest, row.id)
    assert expired.status == "expired"
    assert expired.storage_key is None
    assert not (storage_dir / f"{row.id}.zip").exists()
    recorded = events(db_session, audit_service.EXPORT_EXPIRED)
    assert len(recorded) == 1
    assert recorded[0].resource_id == str(row.id)


def test_expiry_leaves_another_users_live_export_alone(
    api_client, db_session, user_with_token, storage_dir, worker
):
    alice, alice_headers = user_with_token("Alice")
    bob, bob_headers = user_with_token("Bob")
    seed_account(db_session, alice)
    seed_account(db_session, bob)
    old = completed_export(api_client, db_session, worker, alice, alice_headers)
    fresh = completed_export(api_client, db_session, worker, bob, bob_headers)
    stored = db_session.get(DataExportRequest, old.id)
    stored.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()

    tasks.purge_expired_exports()

    assert not (storage_dir / f"{old.id}.zip").exists()
    assert (storage_dir / f"{fresh.id}.zip").exists()
    db_session.expire_all()
    assert db_session.get(DataExportRequest, fresh.id).status == "completed"


def test_expiry_is_idempotent_and_tolerates_a_missing_file(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Idempotent")
    seed_account(db_session, user)
    row = completed_export(api_client, db_session, worker, user, headers)
    (storage_dir / f"{row.id}.zip").unlink()
    stored = db_session.get(DataExportRequest, row.id)
    stored.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()

    first = tasks.purge_expired_exports()
    second = tasks.purge_expired_exports()

    assert first["count"] == 1
    assert second["count"] == 0
    assert len(events(db_session, audit_service.EXPORT_EXPIRED)) == 1


def test_account_purge_removes_the_archive_and_keeps_the_audit_trail(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Purged")
    user_id = user.id
    seed_account(db_session, user)
    row = completed_export(api_client, db_session, worker, user, headers)
    assert (storage_dir / f"{row.id}.zip").exists()
    account_service.request_account_deletion(db_session, user_id=user_id)
    job_id = db_session.scalar(
        select(BackgroundJob.id).where(
            BackgroundJob.user_id == user_id,
            BackgroundJob.job_type == account_service.ACCOUNT_PURGE_JOB_TYPE,
        )
    )

    result = tasks.purge_account(str(job_id))

    assert result["status"] == "completed"
    assert not (storage_dir / f"{row.id}.zip").exists()
    db_session.expire_all()
    assert db_session.get(User, user_id) is None
    assert db_session.scalars(select(DataExportRequest)).all() == []
    # The audit trail outlives the account, as D2 and D4 require.
    surviving = db_session.scalars(select(AuditEvent)).all()
    assert {event.user_id for event in surviving} == {None}
    assert {audit_service.EXPORT_REQUESTED, audit_service.EXPORT_COMPLETED} <= {
        event.action for event in surviving
    }


# --------------------------------------------------------------------------- #
# G. Audit integration
# --------------------------------------------------------------------------- #


def test_audit_metadata_never_carries_content_or_secrets(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Audited")
    seed_account(db_session, user)
    row = completed_export(api_client, db_session, worker, user, headers)

    db_session.expire_all()
    stored = db_session.get(DataExportRequest, row.id)
    recorded = [
        event
        for event in db_session.scalars(select(AuditEvent)).all()
        if event.action.startswith("export.")
    ]
    assert {event.action for event in recorded} == {
        audit_service.EXPORT_REQUESTED,
        audit_service.EXPORT_COMPLETED,
    }
    serialised = " ".join(json.dumps(event.metadata_json) for event in recorded)
    assert SECRET_MEMORY not in serialised
    assert SECRET_NOTE not in serialised
    assert user.email not in serialised
    assert str(storage_dir) not in serialised
    assert stored.storage_key is not None
    assert stored.storage_key not in serialised
    for event in recorded:
        assert set(event.metadata_json) <= {"format", "actor", "user_id", "archive_size_bytes"}


def test_the_worker_events_are_not_attributed_to_the_person(
    api_client, db_session, user_with_token, storage_dir, worker
):
    user, headers = user_with_token("Actor")
    request_export(api_client, headers)
    row = export_row(db_session, user)
    tasks.build_user_export(str(row.id))

    completed = events(db_session, audit_service.EXPORT_COMPLETED)[0]
    assert completed.user_id is None
    assert completed.metadata_json["actor"] == "system"
    assert completed.metadata_json["user_id"] == str(user.id)
    requested = events(db_session, audit_service.EXPORT_REQUESTED)[0]
    assert requested.user_id == user.id


# --------------------------------------------------------------------------- #
# Storage safety
# --------------------------------------------------------------------------- #


def test_a_storage_key_cannot_escape_the_export_directory(storage_dir):
    for key in ("../secret.zip", "sub/dir/export.zip", "/etc/passwd", "..", "", "notes.txt"):
        with pytest.raises(export_storage.ExportStorageError):
            export_storage.path_for(key)


def test_a_stored_archive_is_private_on_disk(storage_dir):
    key = export_storage.storage_key_for(uuid.uuid4())

    size = export_storage.save(key, b"PK-archive-bytes")

    path = storage_dir / key
    assert size == len(b"PK-archive-bytes")
    assert path.stat().st_mode & 0o777 == 0o600
    assert list(storage_dir.iterdir()) == [path]
    assert export_storage.read(key) == b"PK-archive-bytes"


def test_a_missing_archive_reports_storage_error_rather_than_a_path(storage_dir):
    key = export_storage.storage_key_for(uuid.uuid4())

    assert export_storage.exists(key) is False
    with pytest.raises(export_storage.ExportStorageError):
        export_storage.read(key)
    # Deleting something that is not there is not an error: cleanup is idempotent.
    assert export_storage.delete(key) is True

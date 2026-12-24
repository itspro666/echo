"""Account deletion: lock the account now, purge its data after a grace period.

`docs/SPEC.md` promises that account deletion is soft first and then purged by a
worker. The lock happens inside the request; the purge is a durable
`background_jobs` row that Celery Beat dispatches, so it survives a restart and
cannot be lost with the process that accepted the request.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models.account import User
from app.models.system import BackgroundJob
from app.services import audit_service

ACCOUNT_PURGE_JOB_TYPE = "account_purge"

# The specification asks for a grace period without naming one. Thirty days is
# the common statutory window; the account is unusable from the moment it is
# requested, so this only delays the irreversible part.
ACCOUNT_PURGE_GRACE = timedelta(days=30)


def request_account_deletion(session: Session, *, user_id: uuid.UUID) -> BackgroundJob | None:
    """Lock the account and queue one purge, in a single transaction.

    Repeating the request is harmless: the account stays locked, the first
    `deleted_at` timestamp is kept, and the unique dedupe key means a second job
    row is never created.
    """
    user = session.get(User, user_id)
    if user is None:
        raise NotFoundError("user not found")

    now = datetime.now(UTC)
    user.account_status = "pending_deletion"
    user.deleted_at = user.deleted_at or now

    statement = (
        pg_insert(BackgroundJob)
        .values(
            user_id=user_id,
            job_type=ACCOUNT_PURGE_JOB_TYPE,
            status="queued",
            attempts=0,
            payload={"user_id": str(user_id)},
            last_error=None,
            dedupe_key=f"{ACCOUNT_PURGE_JOB_TYPE}:{user_id}",
            created_at=now,
            available_at=now + ACCOUNT_PURGE_GRACE,
            locked_at=None,
            dispatched_at=None,
            finished_at=None,
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
    )
    # `RETURNING` is how PostgreSQL reports whether the row was actually created;
    # the driver's rowcount is -1 for `ON CONFLICT DO NOTHING`.
    inserted_job_id = session.execute(statement.returning(BackgroundJob.id)).scalar_one_or_none()
    if inserted_job_id is not None:
        # One event per request, not per click: a repeated request that queues no
        # new job is the same request as far as the audit trail is concerned.
        audit_service.record_event(
            session,
            action=audit_service.ACCOUNT_DELETION_REQUESTED,
            user_id=user_id,
            resource_type="user",
            resource_id=str(user_id),
            metadata={"grace_days": ACCOUNT_PURGE_GRACE.days},
        )
    session.commit()
    return None


def export_storage_keys(session: Session, *, user_id: uuid.UUID) -> list[str]:
    """Archive keys this account still has on disk, collected before the purge."""
    from app.models.system import DataExportRequest

    keys = session.scalars(
        select(DataExportRequest.storage_key).where(
            DataExportRequest.user_id == user_id,
            DataExportRequest.storage_key.is_not(None),
        )
    ).all()
    return [key for key in keys if key]


def purge_account_data(session: Session, *, user_id: uuid.UUID) -> dict[str, int]:
    """Delete the account and everything it owns, in one statement.

    Every user-owned foreign key is `ON DELETE CASCADE`, so removing the `users`
    row removes memories, versions, entities, relationships, conversations,
    messages, goals, milestones, mood entries, settings, subscriptions, usage,
    notifications, export requests, tokens, consents and background jobs in the
    order the constraints require. `audit_events.user_id` is `ON DELETE SET NULL`
    on purpose: the deletion itself stays auditable, with no owner attached.

    Nothing outside the account is touched — other users' rows are not reachable
    from this statement, and there is no global reference data in the cascade.
    """
    result = session.execute(delete(User).where(User.id == user_id))
    return {"users": result.rowcount}

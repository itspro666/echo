"""Audit events for sensitive operations.

One append-only table already existed (`audit_events`) and one writer
(`auth_service` on registration). This module adds the shared writer and the
names for the operations that had none: account deletion and data export.

Rules the writer enforces by construction: the row joins the caller's
transaction (so a rolled-back operation leaves no event), the actor is a user id
or `None` for a system action, and `metadata` carries identifiers and counts
only — never content, credentials or exception text.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models.account import AuditEvent

# Names follow the `user.registered` convention already used at registration.
ACCOUNT_DELETION_REQUESTED = "account.deletion_requested"
ACCOUNT_PURGED = "account.purged"
ACCOUNT_PURGE_FAILED = "account.purge_failed"
EXPORT_REQUESTED = "export.requested"
EXPORT_COMPLETED = "export.completed"
EXPORT_FAILED = "export.failed"
EXPORT_EXPIRED = "export.expired"


def record_event(
    session: Session,
    *,
    action: str,
    user_id: uuid.UUID | None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    metadata: dict | None = None,
) -> AuditEvent:
    """Append one event to the caller's open transaction.

    Nothing is committed here: the event belongs to the operation it describes,
    so it is durable exactly when that operation is.
    """
    event = AuditEvent(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        occurred_at=datetime.now(UTC),
        metadata_json=metadata or {},
    )
    session.add(event)
    return event

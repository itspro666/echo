"""User settings, privacy controls and data export requests."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.core.errors import ConflictError, NotFoundError
from app.models.account import User
from app.models.system import DataExportRequest, UserSettings
from app.schemas.common import MessageResponse
from app.schemas.insights import SettingsOut, SettingsUpdate
from app.services import account_service, audit_service, export_storage

router = APIRouter(prefix="/settings", tags=["settings"])


def _settings(session: Session, user_id) -> UserSettings:
    settings_row = session.scalar(select(UserSettings).where(UserSettings.user_id == user_id))
    if settings_row is None:
        raise NotFoundError("settings not found")
    return settings_row


@router.get("", response_model=SettingsOut)
def get_settings(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return _settings(session, user.id)


@router.patch("", response_model=SettingsOut)
def update_settings(
    payload: SettingsUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    row = _settings(session, user.id)
    for field_name, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field_name, value)
    session.commit()
    return row


@router.post("/export", response_model=MessageResponse, status_code=202)
def request_export(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """Queue a full export; the worker builds the archive."""
    pending = session.scalar(
        select(DataExportRequest)
        .where(
            DataExportRequest.user_id == user.id,
            DataExportRequest.status.in_(("requested", "processing")),
        )
        .order_by(DataExportRequest.requested_at.desc())
    )
    if pending is not None:
        # One export in flight per account: a repeated request reuses it rather
        # than queueing a second archive for the same data.
        return MessageResponse(message=f"export requested ({pending.id})")

    request = DataExportRequest(
        user_id=user.id,
        status="requested",
        format="json",
        requested_at=datetime.now(UTC),
    )
    session.add(request)
    session.flush()
    # The request was accepted, and that is all that happened: no event claims an
    # archive was built or delivered, because nothing builds one yet.
    audit_service.record_event(
        session,
        action=audit_service.EXPORT_REQUESTED,
        user_id=user.id,
        resource_type="data_export_request",
        resource_id=str(request.id),
        metadata={"format": request.format},
    )
    session.commit()
    return MessageResponse(message=f"export requested ({request.id})")


@router.get("/export/{export_id}/download")
def download_export(
    export_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Download a finished archive, for its owner only.

    A missing export and another user's export answer the same way, so the
    endpoint cannot be used to learn that someone else's export exists.
    """
    request = session.scalar(
        select(DataExportRequest).where(
            DataExportRequest.id == export_id, DataExportRequest.user_id == user.id
        )
    )
    if request is None:
        raise NotFoundError("export not found")
    if request.status in ("requested", "processing"):
        raise ConflictError("export is still being prepared")
    if request.status == "failed":
        raise ConflictError("export failed")
    if request.status == "expired" or (
        request.expires_at is not None and request.expires_at <= datetime.now(UTC)
    ):
        raise ConflictError("export has expired")
    if request.status not in ("completed", "ready") or not request.storage_key:
        raise ConflictError("export is not ready")

    try:
        path = export_storage.path_for(request.storage_key)
    except export_storage.ExportStorageError as exc:
        raise NotFoundError("export archive is not available") from exc
    if not path.is_file():
        raise NotFoundError("export archive is not available")

    completed = request.completed_at or request.requested_at
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"echo-export-{completed.date().isoformat()}.zip",
    )


@router.delete("/account", response_model=MessageResponse)
def request_account_deletion(
    user: User = Depends(get_current_user), session: Session = Depends(get_session)
):
    """Lock the account now; a worker purges its data after the grace period."""
    account_service.request_account_deletion(session, user_id=user.id)
    return MessageResponse(message="account scheduled for deletion")

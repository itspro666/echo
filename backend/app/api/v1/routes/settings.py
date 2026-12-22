"""User settings, privacy controls and data export requests."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.core.errors import NotFoundError
from app.models.account import User
from app.models.system import DataExportRequest, UserSettings
from app.schemas.common import MessageResponse
from app.schemas.insights import SettingsOut, SettingsUpdate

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
def request_export(
    user: User = Depends(get_current_user), session: Session = Depends(get_session)
):
    """Queue a full export; the worker builds the archive."""
    request = DataExportRequest(
        user_id=user.id,
        status="requested",
        format="json",
        requested_at=datetime.now(timezone.utc),
    )
    session.add(request)
    session.commit()
    return MessageResponse(message=f"export requested ({request.id})")


@router.delete("/account", response_model=MessageResponse)
def request_account_deletion(
    user: User = Depends(get_current_user), session: Session = Depends(get_session)
):
    """Mark the account deleted; a worker purges data after the grace period."""
    user.account_status = "pending_deletion"
    user.deleted_at = datetime.now(timezone.utc)
    session.commit()
    return MessageResponse(message="account scheduled for deletion")

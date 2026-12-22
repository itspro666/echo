"""Shared FastAPI dependencies: database session and the current user."""

import uuid
from collections.abc import Iterator

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.security import decode_token
from app.db.session import get_db
from app.models.account import User


def get_session() -> Iterator[Session]:
    yield from get_db()


def _bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthenticationError("missing bearer token")
    return authorization.split(" ", 1)[1].strip()


def get_current_user(
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> User:
    """Resolve the caller from the access token, refusing suspended accounts."""
    payload = decode_token(_bearer_token(authorization), expected_type="access")
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("token subject is invalid") from exc
    user = session.scalar(select(User).where(User.id == user_id))
    if user is None or user.deleted_at is not None:
        raise AuthenticationError("account not found")
    if user.account_status != "active":
        raise PermissionDeniedError("this account is not active")
    return user

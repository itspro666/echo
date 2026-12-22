"""Registration, login and token lifecycle."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AuthenticationError, ConflictError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    token_fingerprint,
    verify_password,
)
from app.models.account import AuditEvent, RefreshToken, User, UserConsent
from app.models.system import UserSettings


def register_user(
    session: Session, *, name: str, email: str, password: str, accepted_terms: bool
) -> User:
    """Create a user with default settings and a consent record."""
    normalised = email.strip().lower()
    existing = session.scalar(select(User).where(User.email == normalised))
    if existing is not None:
        raise ConflictError("an account with this email already exists")

    user = User(
        name=name.strip(),
        email=normalised,
        password_hash=hash_password(password),
        email_verified=False,
        account_status="active",
        subscription_plan="free",
    )
    session.add(user)
    session.flush()

    session.add(
        UserSettings(
            user_id=user.id,
            timezone="UTC",
            preferred_language="en",
            memory_enabled=True,
            personalization_enabled=True,
            ai_provider=settings.ai_provider,
            model_preferences={},
        )
    )
    session.add(
        UserConsent(
            user_id=user.id,
            consent_type="terms_of_service",
            granted=accepted_terms,
            policy_version="1.0",
            recorded_at=datetime.now(timezone.utc),
            context={"source": "registration"},
        )
    )
    session.add(
        AuditEvent(
            user_id=user.id,
            action="user.registered",
            resource_type="user",
            resource_id=str(user.id),
            occurred_at=datetime.now(timezone.utc),
            metadata_json={},
        )
    )
    session.commit()
    return user


def authenticate(session: Session, *, email: str, password: str) -> User:
    """Check credentials without revealing whether the email exists."""
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or user.deleted_at is not None:
        raise AuthenticationError("email or password is incorrect")
    if not verify_password(password, user.password_hash):
        raise AuthenticationError("email or password is incorrect")
    if user.account_status != "active":
        raise AuthenticationError("this account is not active")
    return user


def issue_tokens(session: Session, user: User, *, user_agent: str | None = None,
                 ip_address: str | None = None) -> dict:
    """Create an access/refresh pair and store only the refresh hash."""
    access = create_access_token(user.id)
    refresh, _jti, expires_at = create_refresh_token(user.id)
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=token_fingerprint(refresh),
            issued_at=datetime.now(timezone.utc),
            expires_at=expires_at,
            user_agent=(user_agent or "")[:300] or None,
            ip_address=ip_address,
        )
    )
    session.commit()
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "bearer",
        "expires_in": settings.access_token_minutes * 60,
    }


def rotate_refresh_token(session: Session, refresh_token: str) -> dict:
    """Exchange a valid refresh token for a new pair, revoking the old one."""
    fingerprint = token_fingerprint(refresh_token)
    stored = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == fingerprint))
    now = datetime.now(timezone.utc)
    if stored is None or stored.revoked_at is not None or stored.expires_at < now:
        raise AuthenticationError("refresh token is not valid")
    stored.revoked_at = now
    user = session.get(User, stored.user_id)
    if user is None or user.deleted_at is not None:
        raise AuthenticationError("account not found")
    return issue_tokens(session, user)


def revoke_refresh_token(session: Session, refresh_token: str) -> None:
    fingerprint = token_fingerprint(refresh_token)
    stored = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == fingerprint))
    if stored is not None and stored.revoked_at is None:
        stored.revoked_at = datetime.now(timezone.utc)
        session.commit()


def purge_expired_tokens(session: Session) -> int:
    """Delete refresh tokens that expired more than a day ago."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=1)
    expired = session.scalars(select(RefreshToken).where(RefreshToken.expires_at < cutoff)).all()
    for token in expired:
        session.delete(token)
    session.commit()
    return len(expired)


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()

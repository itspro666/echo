"""Registration, login, refresh and account endpoints."""

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.core.errors import AuthenticationError
from app.core.security import hash_password, verify_password
from app.models.account import User
from app.schemas.auth import (
    LoginRequest,
    PasswordChange,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
    UserUpdate,
)
from app.schemas.common import MessageResponse
from app.services.auth_service import (
    authenticate,
    issue_tokens,
    register_user,
    revoke_refresh_token,
    rotate_refresh_token,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenPair, status_code=201)
def register(payload: RegisterRequest, request: Request, session: Session = Depends(get_session)):
    if not payload.accepted_terms:
        raise AuthenticationError("the terms of service must be accepted")
    user = register_user(
        session,
        name=payload.name,
        email=str(payload.email),
        password=payload.password,
        accepted_terms=payload.accepted_terms,
    )
    return issue_tokens(
        session, user, user_agent=request.headers.get("user-agent"), ip_address=None
    )


@router.post("/login", response_model=TokenPair)
def login(payload: LoginRequest, request: Request, session: Session = Depends(get_session)):
    user = authenticate(session, email=str(payload.email), password=payload.password)
    return issue_tokens(
        session, user, user_agent=request.headers.get("user-agent"), ip_address=None
    )


@router.post("/refresh", response_model=TokenPair)
def refresh(payload: RefreshRequest, session: Session = Depends(get_session)):
    return rotate_refresh_token(session, payload.refresh_token)


@router.post("/logout", response_model=MessageResponse)
def logout(payload: RefreshRequest, session: Session = Depends(get_session)):
    revoke_refresh_token(session, payload.refresh_token)
    return MessageResponse(message="logged out")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(
    payload: UserUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    if payload.name:
        user.name = payload.name
        session.commit()
    return user


@router.post("/change-password", response_model=MessageResponse)
def change_password(
    payload: PasswordChange,
    authorization: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    if not verify_password(payload.current_password, user.password_hash):
        raise AuthenticationError("current password is incorrect")
    user.password_hash = hash_password(payload.new_password)
    session.commit()
    return MessageResponse(message="password updated")

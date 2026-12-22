"""Liveness and readiness endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.core.config import settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    """Process is up; does not touch dependencies."""
    return {"status": "ok", "env": settings.env, "version": "0.1.0"}


@router.get("/health/ready")
def ready(session: Session = Depends(get_session)) -> dict:
    """Process is up and the database answers a trivial query."""
    session.execute(text("SELECT 1"))
    return {"status": "ready", "database": "ok", "ai_provider": settings.ai_provider}

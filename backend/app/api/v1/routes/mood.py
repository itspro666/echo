"""Mood journal: self-reported entries only."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.models.account import User
from app.models.insights import MoodLog
from app.schemas.insights import MoodCreate, MoodOut

router = APIRouter(prefix="/mood", tags=["mood"])


@router.post("", response_model=MoodOut, status_code=201)
def log_mood(
    payload: MoodCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    entry = MoodLog(
        user_id=user.id,
        mood_score=payload.mood_score,
        emotion_label=payload.emotion_label,
        user_note=payload.user_note,
        created_at=datetime.now(timezone.utc),
    )
    session.add(entry)
    session.commit()
    return entry


@router.get("", response_model=list[MoodOut])
def list_mood(
    limit: int = Query(default=30, ge=1, le=365),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    return list(
        session.scalars(
            select(MoodLog)
            .where(MoodLog.user_id == user.id)
            .order_by(MoodLog.created_at.desc())
            .limit(limit)
        ).all()
    )

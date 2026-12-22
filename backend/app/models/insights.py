"""Mood journal.

Mood scores are self-reported notes, not measurements, and nothing here is used
to infer or label a mental health condition.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin


class MoodLog(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "mood_logs"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    mood_score: Mapped[int] = mapped_column(Integer, nullable=False)
    emotion_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    user_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("mood_score >= 1 AND mood_score <= 5", name="mood_score_range"),
        Index("ix_mood_logs_user_created", "user_id", "created_at"),
    )

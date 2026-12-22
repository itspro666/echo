"""Mood journal and settings schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class MoodCreate(BaseModel):
    mood_score: int = Field(ge=1, le=5)
    emotion_label: str | None = Field(default=None, max_length=60)
    user_note: str | None = Field(default=None, max_length=2000)


class MoodOut(ORMModel):
    id: uuid.UUID
    mood_score: int
    emotion_label: str | None = None
    user_note: str | None = None
    created_at: datetime


class SettingsOut(ORMModel):
    timezone: str
    preferred_language: str
    memory_enabled: bool
    personalization_enabled: bool
    ai_provider: str
    model_preferences: dict = Field(default_factory=dict)


class SettingsUpdate(BaseModel):
    timezone: str | None = Field(default=None, max_length=64)
    preferred_language: str | None = Field(default=None, max_length=16)
    memory_enabled: bool | None = None
    personalization_enabled: bool | None = None
    ai_provider: str | None = Field(default=None, max_length=32)
    model_preferences: dict | None = None

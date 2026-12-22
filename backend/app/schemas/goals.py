"""Goal schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class MilestoneCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    position: int = 0


class MilestoneOut(ORMModel):
    id: uuid.UUID
    title: str
    description: str | None = None
    status: str
    position: int
    completed_at: datetime | None = None


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    priority: float = Field(default=0.5, ge=0, le=1)
    target_date: date | None = None
    milestones: list[MilestoneCreate] = Field(default_factory=list)


class GoalUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    status: str | None = None
    priority: float | None = Field(default=None, ge=0, le=1)
    target_date: date | None = None
    progress_percentage: float | None = Field(default=None, ge=0, le=100)


class GoalOut(ORMModel):
    id: uuid.UUID
    title: str
    description: str | None = None
    status: str
    priority: float
    target_date: date | None = None
    progress_percentage: float
    created_at: datetime
    milestones: list[MilestoneOut] = Field(default_factory=list)

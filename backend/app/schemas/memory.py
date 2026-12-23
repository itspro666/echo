"""Memory schemas."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

MEMORY_TYPE_VALUES = (
    "personal_fact",
    "preference",
    "goal",
    "experience",
    "event",
    "knowledge",
    "decision",
    "relationship",
    "learning_progress",
    "confirmed_pattern",
)


class MemoryOut(ORMModel):
    id: uuid.UUID
    content: str
    summary: str | None = None
    memory_type: str
    state: str
    importance_score: float
    confidence_score: float
    verification_status: str
    tags: list[str] = Field(default_factory=list)
    source_conversation_id: uuid.UUID | None = None
    source_message_id: uuid.UUID | None = None
    superseded_by_memory_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime
    last_accessed_at: datetime | None = None


class MemoryCreate(BaseModel):
    content: str = Field(min_length=3, max_length=4000)
    memory_type: str = "personal_fact"
    importance_score: float = Field(default=0.6, ge=0, le=1)
    confidence_score: float = Field(default=1.0, ge=0, le=1)
    tags: list[str] = Field(default_factory=list)


class MemoryUpdate(BaseModel):
    content: str | None = Field(default=None, min_length=3, max_length=4000)
    memory_type: str | None = None
    importance_score: float | None = Field(default=None, ge=0, le=1)
    state: Literal["active", "candidate", "archived"] | None = None
    tags: list[str] | None = None


class MemorySearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    limit: int = Field(default=5, ge=1, le=20)


class MemoryVersionOut(ORMModel):
    id: uuid.UUID
    version: int
    content: str
    change_reason: str
    changed_by: str
    source_message_id: uuid.UUID | None = None
    source_conversation_id: uuid.UUID | None = None
    related_memory_id: uuid.UUID | None = None
    created_at: datetime


class MemoryConflictRequest(BaseModel):
    related_memory_id: uuid.UUID


class MemoryConflictResolutionRequest(MemoryConflictRequest):
    resolution: Literal["keep_both", "supersede_related"]


class MemoryConflictOut(BaseModel):
    memory: MemoryOut
    related_memory: MemoryOut

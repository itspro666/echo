"""Conversation and message schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationOut(ORMModel):
    id: uuid.UUID
    title: str
    status: str
    created_at: datetime
    updated_at: datetime


class MessageOut(ORMModel):
    id: uuid.UUID
    role: str
    content: str
    token_count: int | None = None
    created_at: datetime
    metadata: dict = Field(default_factory=dict, validation_alias="metadata_json")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: uuid.UUID | None = None


class MemoryReference(BaseModel):
    id: uuid.UUID
    content: str
    memory_type: str
    confidence: float


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    reply: str
    memory_references: list[MemoryReference] = Field(default_factory=list)
    usage: dict = Field(default_factory=dict)

"""The memory engine's storage: memories, versions, entities, relationships."""

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import settings
from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

MEMORY_TYPES = (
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

MEMORY_STATES = ("candidate", "active", "superseded", "archived", "deleted")
VERIFICATION_STATES = ("ai_extracted", "user_confirmed", "user_corrected", "disputed")


class Memory(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One durable piece of user context.

    `memory_type` is a string rather than an enum type so that adding a type does
    not need a migration; the allowed values live in MEMORY_TYPES and are checked
    in the service layer.
    """

    __tablename__ = "memories"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(String(300), nullable=True)
    memory_type: Mapped[str] = mapped_column(String(40), nullable=False, default="knowledge")
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="candidate")
    importance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    verification_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="ai_extracted"
    )
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    source_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    superseded_by_memory_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("memories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(settings.embedding_dimensions), nullable=True
    )
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    last_accessed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    access_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    versions: Mapped[list["MemoryVersion"]] = relationship(
        back_populates="memory",
        cascade="all, delete-orphan",
        foreign_keys="MemoryVersion.memory_id",
    )

    __table_args__ = (
        CheckConstraint("importance_score >= 0 AND importance_score <= 1", name="importance_range"),
        CheckConstraint("confidence_score >= 0 AND confidence_score <= 1", name="confidence_range"),
        Index("ix_memories_user_state", "user_id", "state"),
        Index("ix_memories_user_type", "user_id", "memory_type"),
        Index("ix_memories_user_importance", "user_id", "importance_score"),
    )


class MemoryVersion(Base, UUIDPrimaryKeyMixin):
    """A content revision, duplicate observation, or user-reviewed conflict event."""

    __tablename__ = "memory_versions"

    memory_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("memories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    change_reason: Mapped[str] = mapped_column(String(120), nullable=False, default="update")
    changed_by: Mapped[str] = mapped_column(String(24), nullable=False, default="system")
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    source_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    related_memory_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("memories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    memory: Mapped["Memory"] = relationship(
        back_populates="versions",
        foreign_keys=[memory_id],
    )


class MemoryEntity(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A person, project, event or topic that memories can point at."""

    __tablename__ = "memory_entities"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False, default="topic")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, default=dict, nullable=False)

    __table_args__ = (Index("ix_memory_entities_user_name", "user_id", "name", unique=True),)


class MemoryRelationship(Base, UUIDPrimaryKeyMixin):
    """A typed edge between two entities."""

    __tablename__ = "memory_relationships"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("memory_entities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("memory_entities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    relationship_type: Mapped[str] = mapped_column(String(60), nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index(
            "ix_memory_relationships_edge",
            "user_id",
            "source_entity_id",
            "target_entity_id",
            "relationship_type",
            unique=True,
        ),
    )


class MemoryAccessLog(Base, UUIDPrimaryKeyMixin):
    """Why a memory was retrieved — the audit trail behind 'why do you know this?'."""

    __tablename__ = "memory_access_logs"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    memory_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("memories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    access_reason: Mapped[str] = mapped_column(String(120), nullable=False)
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    surfaced_to_user: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

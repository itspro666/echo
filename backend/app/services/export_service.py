"""Assemble a user's data into one JSON-per-domain ZIP archive.

Every query is scoped by `user_id`, and every field written out is named
explicitly: nothing is serialised from an ORM model wholesale, so a column added
later cannot leak into an export by accident. Secrets (password hash, tokens,
API keys) and internal records (audit events, background jobs, consents) are
deliberately absent — see `docs/DATABASE.md`.

The archive is built in memory. The rows are read in one session and one
transaction, so the archive is a single consistent read of the account: it can
never mix two points in time.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.account import User
from app.models.chat import Conversation, Message
from app.models.goals import Goal, GoalMilestone
from app.models.insights import MoodLog
from app.models.memory import Memory, MemoryEntity, MemoryRelationship, MemoryVersion
from app.models.system import UserSettings

EXPORT_FORMAT = "echo-export"
EXPORT_VERSION = 1

# The files a complete archive always contains, even when the domain is empty.
REQUIRED_FILES = (
    "manifest.json",
    "profile.json",
    "settings.json",
    "memories.json",
    "memory_versions.json",
    "entities.json",
    "relationships.json",
    "conversations.json",
    "messages.json",
    "goals.json",
    "mood.json",
)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value is not None else None


def _dump(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")


def _profile(user: User) -> dict:
    return {
        "id": str(user.id),
        "name": user.name,
        "email": user.email,
        "email_verified": user.email_verified,
        "account_status": user.account_status,
        "subscription_plan": user.subscription_plan,
        "created_at": _iso(user.created_at),
        "updated_at": _iso(user.updated_at),
    }


def _settings(row: UserSettings | None) -> dict:
    if row is None:
        return {}
    return {
        "timezone": row.timezone,
        "preferred_language": row.preferred_language,
        "memory_enabled": row.memory_enabled,
        "personalization_enabled": row.personalization_enabled,
        "ai_provider": row.ai_provider,
        "model_preferences": row.model_preferences,
    }


def _memory(row: Memory) -> dict:
    return {
        "id": str(row.id),
        "content": row.content,
        "summary": row.summary,
        "memory_type": row.memory_type,
        "state": row.state,
        "importance_score": row.importance_score,
        "confidence_score": row.confidence_score,
        "verification_status": row.verification_status,
        "tags": row.tags,
        "source_message_id": str(row.source_message_id) if row.source_message_id else None,
        "source_conversation_id": (
            str(row.source_conversation_id) if row.source_conversation_id else None
        ),
        "superseded_by_memory_id": (
            str(row.superseded_by_memory_id) if row.superseded_by_memory_id else None
        ),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "deleted_at": _iso(row.deleted_at),
        "last_accessed_at": _iso(row.last_accessed_at),
        "access_count": row.access_count,
        "expires_at": _iso(row.expires_at),
    }


def _memory_version(row: MemoryVersion) -> dict:
    return {
        "id": str(row.id),
        "memory_id": str(row.memory_id),
        "version": row.version,
        "content": row.content,
        "change_reason": row.change_reason,
        "changed_by": row.changed_by,
        "source_message_id": str(row.source_message_id) if row.source_message_id else None,
        "source_conversation_id": (
            str(row.source_conversation_id) if row.source_conversation_id else None
        ),
        "related_memory_id": str(row.related_memory_id) if row.related_memory_id else None,
        "created_at": _iso(row.created_at),
    }


def _entity(row: MemoryEntity) -> dict:
    return {
        "id": str(row.id),
        "name": row.name,
        "entity_type": row.entity_type,
        "description": row.description,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _relationship(row: MemoryRelationship) -> dict:
    return {
        "id": str(row.id),
        "source_entity_id": str(row.source_entity_id),
        "target_entity_id": str(row.target_entity_id),
        "relationship_type": row.relationship_type,
        "confidence_score": row.confidence_score,
        "created_at": _iso(row.created_at),
    }


def _conversation(row: Conversation) -> dict:
    return {
        "id": str(row.id),
        "title": row.title,
        "status": row.status,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "archived_at": _iso(row.archived_at),
    }


def _message(row: Message) -> dict:
    return {
        "id": str(row.id),
        "conversation_id": str(row.conversation_id),
        "role": row.role,
        "content": row.content,
        "created_at": _iso(row.created_at),
        "edited_at": _iso(row.edited_at),
    }


def _goal(row: Goal, milestones: list[GoalMilestone]) -> dict:
    return {
        "id": str(row.id),
        "title": row.title,
        "description": row.description,
        "status": row.status,
        "priority": row.priority,
        "target_date": row.target_date.isoformat() if row.target_date else None,
        "progress_percentage": row.progress_percentage,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "completed_at": _iso(row.completed_at),
        "milestones": [
            {
                "id": str(milestone.id),
                "title": milestone.title,
                "description": milestone.description,
                "status": milestone.status,
                "position": milestone.position,
                "created_at": _iso(milestone.created_at),
                "completed_at": _iso(milestone.completed_at),
            }
            for milestone in milestones
        ],
    }


def _mood(row: MoodLog) -> dict:
    return {
        "id": str(row.id),
        "mood_score": row.mood_score,
        "emotion_label": row.emotion_label,
        "user_note": row.user_note,
        "created_at": _iso(row.created_at),
    }


def collect_domains(session: Session, *, user_id: uuid.UUID) -> dict[str, list | dict]:
    """Read one account's data, every query scoped by its user id."""
    user = session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise LookupError("account not found")

    memories = list(
        session.scalars(
            select(Memory).where(Memory.user_id == user_id).order_by(Memory.created_at, Memory.id)
        ).all()
    )
    # Memory versions have no user_id of their own: they are reached through the
    # memory that owns them.
    versions = list(
        session.scalars(
            select(MemoryVersion)
            .join(Memory, Memory.id == MemoryVersion.memory_id)
            .where(Memory.user_id == user_id)
            .order_by(MemoryVersion.memory_id, MemoryVersion.version)
        ).all()
    )
    entities = list(
        session.scalars(
            select(MemoryEntity)
            .where(MemoryEntity.user_id == user_id)
            .order_by(MemoryEntity.name, MemoryEntity.id)
        ).all()
    )
    relationships = list(
        session.scalars(
            select(MemoryRelationship)
            .where(MemoryRelationship.user_id == user_id)
            .order_by(MemoryRelationship.created_at, MemoryRelationship.id)
        ).all()
    )
    conversations = list(
        session.scalars(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.created_at, Conversation.id)
        ).all()
    )
    messages = list(
        session.scalars(
            select(Message)
            .where(Message.user_id == user_id)
            .order_by(Message.created_at, Message.id)
        ).all()
    )
    goals = list(
        session.scalars(
            select(Goal).where(Goal.user_id == user_id).order_by(Goal.created_at, Goal.id)
        ).all()
    )
    milestones = list(
        session.scalars(
            select(GoalMilestone)
            .join(Goal, Goal.id == GoalMilestone.goal_id)
            .where(Goal.user_id == user_id)
            .order_by(GoalMilestone.goal_id, GoalMilestone.position, GoalMilestone.id)
        ).all()
    )
    mood = list(
        session.scalars(
            select(MoodLog)
            .where(MoodLog.user_id == user_id)
            .order_by(MoodLog.created_at, MoodLog.id)
        ).all()
    )
    settings_row = session.scalar(select(UserSettings).where(UserSettings.user_id == user_id))

    milestones_by_goal: dict[uuid.UUID, list[GoalMilestone]] = {}
    for milestone in milestones:
        milestones_by_goal.setdefault(milestone.goal_id, []).append(milestone)

    return {
        "profile.json": _profile(user),
        "settings.json": _settings(settings_row),
        "memories.json": [_memory(row) for row in memories],
        "memory_versions.json": [_memory_version(row) for row in versions],
        "entities.json": [_entity(row) for row in entities],
        "relationships.json": [_relationship(row) for row in relationships],
        "conversations.json": [_conversation(row) for row in conversations],
        "messages.json": [_message(row) for row in messages],
        "goals.json": [_goal(row, milestones_by_goal.get(row.id, [])) for row in goals],
        "mood.json": [_mood(row) for row in mood],
    }


def pack_archive(domains: dict[str, list | dict], *, user_id: uuid.UUID) -> bytes:
    """Write the domains and a manifest into one deterministic ZIP."""
    manifest = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "user_id": str(user_id),
        "files": sorted(domains),
        "counts": {
            name.removesuffix(".json"): len(value) for name, value in sorted(domains.items())
        },
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(domains):
            archive.writestr(name, _dump(domains[name]))
        archive.writestr("manifest.json", _dump(manifest))
    return buffer.getvalue()


def verify_archive(data: bytes, *, user_id: uuid.UUID) -> None:
    """Open the archive we just built and check it is whole.

    Raises ValueError if the ZIP is unreadable, a required file is missing, or
    the manifest does not describe this account.
    """
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if archive.testzip() is not None:
            raise ValueError("export archive is corrupt")
        names = set(archive.namelist())
        missing = set(REQUIRED_FILES) - names
        if missing:
            raise ValueError(f"export archive is missing {sorted(missing)}")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("user_id") != str(user_id):
            raise ValueError("export archive belongs to another account")
        if manifest.get("format") != EXPORT_FORMAT:
            raise ValueError("export archive has an unexpected format")

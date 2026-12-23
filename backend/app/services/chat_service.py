"""Chat orchestration: history, memory retrieval, prompt, model call, persistence."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFoundError, PermissionDeniedError
from app.core.logging import get_logger
from app.models.chat import Conversation, Message
from app.models.goals import Goal
from app.models.system import BackgroundJob, UserSettings
from app.providers.base import ChatMessage
from app.providers.registry import get_ai_provider, get_embedding_provider
from app.services.memory_engine.extraction import classify
from app.services.memory_service import retrieve
from app.services.reasoning.prompt import build_system_prompt, build_user_context

logger = get_logger(__name__)

HISTORY_LIMIT = 12


def get_or_create_conversation(
    session: Session, *, user_id: uuid.UUID, conversation_id: uuid.UUID | None, first_message: str
) -> Conversation:
    if conversation_id is None:
        title = first_message.strip().split("\n", 1)[0][:60] or "New conversation"
        conversation = Conversation(user_id=user_id, title=title, status="active")
        session.add(conversation)
        session.commit()
        return conversation

    conversation = session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user_id
        )
    )
    if conversation is None:
        raise NotFoundError("conversation not found")
    if conversation.status != "active":
        raise PermissionDeniedError("this conversation is not active")
    return conversation


def list_messages(
    session: Session, *, conversation: Conversation, limit: int = 100
) -> list[Message]:
    rows = session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at.asc())
        .limit(limit)
    ).all()
    return list(rows)


def _recent_history(session: Session, conversation: Conversation) -> list[dict]:
    rows = session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at.desc())
        .limit(HISTORY_LIMIT)
    ).all()
    return [{"role": row.role, "content": row.content} for row in reversed(list(rows))]


def _active_goals(session: Session, user_id: uuid.UUID, limit: int = 5) -> list[dict]:
    rows = session.scalars(
        select(Goal)
        .where(Goal.user_id == user_id, Goal.status == "active")
        .order_by(Goal.priority.desc())
        .limit(limit)
    ).all()
    return [
        {
            "title": goal.title,
            "status": goal.status,
            "progress": goal.progress_percentage,
        }
        for goal in rows
    ]


def _settings(session: Session, user_id: uuid.UUID) -> UserSettings | None:
    return session.scalar(select(UserSettings).where(UserSettings.user_id == user_id))


def prepare_turn(
    session: Session, *, user_id: uuid.UUID, conversation: Conversation, user_message: str
) -> tuple[Message, list, list[ChatMessage]]:
    """Persist the user message, gather context and build the provider messages."""
    user_row = Message(
        conversation_id=conversation.id,
        user_id=user_id,
        role="user",
        content=user_message,
        metadata_json={},
    )
    session.add(user_row)
    session.commit()

    prefs = _settings(session, user_id)
    memories = []
    if prefs is None or prefs.memory_enabled:
        query_embedding = None
        try:
            query_embedding = _safe_embedding(user_message)
        except Exception:  # noqa: BLE001 - retrieval degrades to lexical
            logger.info("embedding unavailable, using lexical retrieval only")
        memories = retrieve(
            session,
            user_id=user_id,
            query_text=user_message,
            query_embedding=query_embedding,
            message_id=user_row.id,
        )

    context = build_user_context(
        user_message=user_message,
        memories=[
            {
                "content": candidate.content,
                "memory_type": candidate.memory_type,
                "confidence": candidate.confidence,
                "created_at": candidate.created_at.strftime("%d %b %Y"),
            }
            for candidate in memories
        ],
        goals=_active_goals(session, user_id),
        recent_messages=_recent_history(session, conversation),
        user_profile={"language": prefs.preferred_language if prefs else "en"},
        local_datetime=datetime.now(UTC),
        timezone_name=prefs.timezone if prefs else "UTC",
    )
    messages = [
        ChatMessage(role="system", content=build_system_prompt()),
        ChatMessage(role="user", content=context),
    ]
    return user_row, memories, messages


def _safe_embedding(text: str) -> list[float] | None:
    """Embeddings are optional at runtime: a missing key must not break chat."""
    if not settings.openai_api_key:
        return None
    provider = get_embedding_provider()
    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(provider.generate_embedding(text))
    raise RuntimeError("synchronous embedding helper cannot run inside an active event loop")


def _record_memory_extraction_job(
    session: Session,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
) -> bool:
    """Write a durable extraction outbox row alongside the assistant reply."""
    now = datetime.now(UTC)
    result = session.execute(
        pg_insert(BackgroundJob)
        .values(
            user_id=user_id,
            job_type="memory_extraction",
            status="queued",
            attempts=0,
            payload={
                "conversation_id": str(conversation_id),
                "message_id": str(message_id),
                "user_id": str(user_id),
            },
            last_error=None,
            dedupe_key=f"memory_extraction:{message_id}",
            created_at=now,
            available_at=now,
            locked_at=None,
            dispatched_at=None,
            finished_at=None,
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
    )
    return result.rowcount == 1


def complete_turn(
    session: Session,
    *,
    user_id: uuid.UUID,
    conversation: Conversation,
    user_row: Message,
    memories,
    messages: list[ChatMessage],
    reply_text: str,
    usage: dict | None = None,
) -> Message:
    """Persist the assistant reply and eligible extraction work atomically."""
    assistant_row = Message(
        conversation_id=conversation.id,
        user_id=user_id,
        role="assistant",
        content=reply_text,
        metadata_json={
            "memory_ids": [candidate.id for candidate in memories],
            "usage": usage or {},
        },
    )
    session.add(assistant_row)
    conversation.updated_at = datetime.now(UTC)

    prefs = _settings(session, user_id)
    signals = classify(user_row.content)
    if signals.worth_remembering and (prefs is None or prefs.memory_enabled):
        _record_memory_extraction_job(
            session,
            user_id=user_id,
            conversation_id=conversation.id,
            message_id=user_row.id,
        )

    # The assistant reply and its durable background work are committed together.
    session.commit()
    return assistant_row


async def generate_reply_async(messages: list[ChatMessage]) -> tuple[str, dict]:
    """Call the provider from inside a running event loop."""
    provider = get_ai_provider()
    result = await provider.generate_response(messages)
    usage = {
        "prompt_tokens": result.usage.prompt_tokens,
        "completion_tokens": result.usage.completion_tokens,
        "model": result.model,
    }
    return result.text, usage


def generate_reply(messages: list[ChatMessage]) -> tuple[str, dict]:
    """Call the provider from a thread that owns its loop.

    `POST /api/v1/chat` is a sync endpoint, so Starlette runs it in a worker
    thread with no current event loop: `asyncio.run` builds a private one for
    the call, which is what makes this safe there. Callers already inside a loop
    must await `generate_reply_async` instead.
    """
    return asyncio.run(generate_reply_async(messages))

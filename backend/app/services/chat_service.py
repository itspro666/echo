"""Chat orchestration: history, memory retrieval, prompt, model call, persistence."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import NotFoundError, PermissionDeniedError
from app.core.logging import get_logger
from app.models.chat import Conversation, Message
from app.models.goals import Goal
from app.models.system import UserSettings
from app.providers.base import ChatMessage
from app.providers.registry import get_ai_provider, get_embedding_provider
from app.services.memory_engine.model_extraction import draft_memory_async
from app.services.memory_service import create_memory, retrieve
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

    existing = session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user_id
        )
    )
    if existing is None:
        raise NotFoundError("conversation not found")
    if existing.status != "active":
        raise PermissionDeniedError("this conversation is not active")
    return existing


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
) -> tuple[Message, list, list[ChatMessage], list[float] | None]:
    """Persist the user message, gather context and build the provider messages.

    The query embedding is returned so the caller can reuse it when storing the
    memory extracted from the same message, instead of paying for it twice.
    """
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
    memory_enabled = prefs is None or prefs.memory_enabled
    memories = []
    query_embedding: list[float] | None = None
    if memory_enabled:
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
    return user_row, memories, messages, query_embedding


async def embed_text(text: str) -> list[float] | None:
    """Embed one string, or return None when no provider is configured."""
    if not settings.openai_api_key:
        return None
    provider = get_embedding_provider()
    return await provider.generate_embedding(text)


def _safe_embedding(text: str) -> list[float] | None:
    """Sync entry point for threadpool routes and Celery tasks.

    `asyncio.run` builds a private event loop for the calling thread, so this is
    safe from a worker thread and never touches a loop that is already running.
    Callers running inside an event loop must await `embed_text` instead.
    """
    return asyncio.run(embed_text(text))


async def complete_turn(
    session: Session,
    *,
    user_id: uuid.UUID,
    conversation: Conversation,
    user_row: Message,
    memories,
    messages: list[ChatMessage],
    reply_text: str,
    usage: dict | None = None,
    embedding: list[float] | None = None,
) -> Message:
    """Persist the assistant reply and schedule memory extraction.

    `embedding` is the vector already computed for this message, if any; passing
    it avoids a second provider round trip for the same text. Extraction follows
    the same switch as retrieval: memory off means nothing new is stored.

    Async because the streaming route calls it from inside the event loop, and
    the extraction pass is a provider call that must not block it.
    """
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
    session.commit()

    prefs = _settings(session, user_id)
    if prefs is None or prefs.memory_enabled:
        draft = await draft_memory_async(user_row.content)
        if draft is not None:
            try:
                create_memory(
                    session,
                    user_id=user_id,
                    content=draft.content,
                    memory_type=draft.memory_type,
                    importance=draft.importance,
                    confidence=draft.confidence,
                    embedding=embedding,
                    source_message_id=user_row.id,
                    source_conversation_id=conversation.id,
                    tags=draft.tags,
                )
            except Exception:  # noqa: BLE001 - memory extraction is best-effort here
                logger.warning("memory extraction failed for message %s", user_row.id)
    return assistant_row


async def generate_reply_async(messages: list[ChatMessage]) -> tuple[str, dict]:
    """Call the provider from inside an event loop."""
    provider = get_ai_provider()
    result = await provider.generate_response(messages)
    usage = {
        "prompt_tokens": result.usage.prompt_tokens,
        "completion_tokens": result.usage.completion_tokens,
        "model": result.model,
    }
    return result.text, usage


def generate_reply(messages: list[ChatMessage]) -> tuple[str, dict]:
    """Call the provider synchronously, for routes that run in the threadpool."""
    return asyncio.run(generate_reply_async(messages))

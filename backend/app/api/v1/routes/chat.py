"""Conversations, messages and chat completion."""

import json
import traceback
import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.models.account import User
from app.models.chat import Conversation
from app.providers.registry import get_ai_provider
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationCreate,
    ConversationOut,
    MemoryReference,
    MessageOut,
)
from app.schemas.common import MessageResponse
from app.services import chat_service

logger = get_logger(__name__)

# The client is told only that the reply failed. Exception text is
# server-controlled free text: a provider error can carry a key, a request URL
# or the user's own words, so it never leaves the process.
GENERIC_STREAM_ERROR = "the response could not be completed"

router = APIRouter(tags=["chat"])


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(
    payload: ConversationCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    conversation = Conversation(
        user_id=user.id, title=payload.title or "New conversation", status="active"
    )
    session.add(conversation)
    session.commit()
    return conversation


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    rows = session.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.id, Conversation.status != "deleted")
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows)


@router.delete("/conversations/{conversation_id}", response_model=MessageResponse)
def delete_conversation(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    conversation = session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user.id
        )
    )
    if conversation is None:
        raise NotFoundError("conversation not found")
    conversation.status = "deleted"
    session.commit()
    return MessageResponse(message="conversation deleted")


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def conversation_messages(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    conversation = session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user.id
        )
    )
    if conversation is None:
        raise NotFoundError("conversation not found")
    return chat_service.list_messages(session, conversation=conversation)


@router.post("/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """One request in, one grounded answer out."""
    conversation = chat_service.get_or_create_conversation(
        session,
        user_id=user.id,
        conversation_id=payload.conversation_id,
        first_message=payload.message,
    )
    user_row, memories, messages = chat_service.prepare_turn(
        session, user_id=user.id, conversation=conversation, user_message=payload.message
    )
    reply, usage = chat_service.generate_reply(messages)
    assistant_row = chat_service.complete_turn(
        session,
        user_id=user.id,
        conversation=conversation,
        user_row=user_row,
        memories=memories,
        messages=messages,
        reply_text=reply,
        usage=usage,
    )
    return ChatResponse(
        conversation_id=conversation.id,
        message_id=assistant_row.id,
        reply=reply,
        memory_references=[
            MemoryReference(
                id=uuid.UUID(candidate.id),
                content=candidate.content[:200],
                memory_type=candidate.memory_type,
                confidence=candidate.confidence,
            )
            for candidate in memories
        ],
        usage=usage,
    )


@router.post("/chat/stream")
def chat_stream(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Server-sent events: token deltas, then a final metadata event."""
    conversation = chat_service.get_or_create_conversation(
        session,
        user_id=user.id,
        conversation_id=payload.conversation_id,
        first_message=payload.message,
    )
    user_row, memories, messages = chat_service.prepare_turn(
        session, user_id=user.id, conversation=conversation, user_message=payload.message
    )
    provider = get_ai_provider()

    async def event_stream():
        collected: list[str] = []
        yield f"data: {json.dumps({'type': 'start', 'conversation_id': str(conversation.id)})}\n\n"
        try:
            async for delta in provider.stream_response(messages):
                collected.append(delta)
                yield f"data: {json.dumps({'type': 'delta', 'text': delta})}\n\n"
        except Exception as exc:  # noqa: BLE001 - surfaced to the client as an event
            # Diagnostics stay server-side, and carry only what locates the
            # failure: the exception class and the frames, never its message.
            logger.error(
                "chat stream failed",
                extra={
                    "extra_fields": {
                        "conversation_id": str(conversation.id),
                        "error_type": type(exc).__name__,
                        "frames": [
                            frame.strip() for frame in traceback.format_tb(exc.__traceback__)
                        ],
                    }
                },
            )
            yield f"data: {json.dumps({'type': 'error', 'message': GENERIC_STREAM_ERROR})}\n\n"
        reply = "".join(collected)
        assistant_row = chat_service.complete_turn(
            session,
            user_id=user.id,
            conversation=conversation,
            user_row=user_row,
            memories=memories,
            messages=messages,
            reply_text=reply,
        )
        yield f"data: {json.dumps({'type': 'done', 'message_id': str(assistant_row.id)})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")

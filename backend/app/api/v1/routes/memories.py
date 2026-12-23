"""Memory Center: inspect, search, edit, confirm and delete memories."""

# ruff: noqa: B008  # FastAPI dependencies are intentionally declared with Depends defaults.

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.core.errors import EchoError
from app.models.account import User
from app.schemas.common import MessageResponse
from app.schemas.memory import (
    MemoryConflictOut,
    MemoryConflictRequest,
    MemoryConflictResolutionRequest,
    MemoryCreate,
    MemoryOut,
    MemorySearchRequest,
    MemoryUpdate,
    MemoryVersionBatchOut,
    MemoryVersionOut,
)
from app.services import memory_service

router = APIRouter(prefix="/memories", tags=["memories"])


@router.get("", response_model=list[MemoryOut])
def list_memories(
    memory_type: str | None = Query(default=None),
    # Mirrors MEMORY_STATES. Typed rather than a free string so a value that
    # cannot match any row (for example `disputed`, which is a verification
    # status) is rejected instead of silently returning an empty list.
    state: Literal["candidate", "active", "superseded", "archived", "deleted"] | None = Query(
        default="active"
    ),
    verification_status: (
        Literal["ai_extracted", "user_confirmed", "user_corrected", "disputed"] | None
    ) = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    return memory_service.list_memories(
        session,
        user_id=user.id,
        memory_type=memory_type,
        state=state,
        verification_status=verification_status,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=MemoryOut, status_code=201)
def create_memory(
    payload: MemoryCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """A memory the user adds directly is trusted, not AI-inferred."""
    return memory_service.create_memory(
        session,
        user_id=user.id,
        content=payload.content,
        memory_type=payload.memory_type,
        importance=payload.importance_score,
        confidence=payload.confidence_score,
        verification_status="user_confirmed",
        tags=payload.tags,
    )


@router.post("/search", response_model=list[MemoryOut])
def search_memories(
    payload: MemorySearchRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    candidates = memory_service.retrieve(
        session,
        user_id=user.id,
        query_text=payload.query,
        limit=payload.limit,
        record_access=False,
    )
    ids = [uuid.UUID(candidate.id) for candidate in candidates]
    if not ids:
        return []
    return [memory_service.get_memory(session, user_id=user.id, memory_id=mid) for mid in ids]


MAX_VERSION_BATCH_IDS = 100


def _parse_memory_ids(ids: str) -> list[uuid.UUID]:
    """Parse a comma-separated id list, rejecting anything malformed or oversized."""
    requested = [value.strip() for value in ids.split(",") if value.strip()]
    if len(requested) > MAX_VERSION_BATCH_IDS:
        raise EchoError(f"at most {MAX_VERSION_BATCH_IDS} memory ids can be requested at once")
    parsed: list[uuid.UUID] = []
    for value in requested:
        try:
            parsed.append(uuid.UUID(value))
        except ValueError as exc:
            raise EchoError("memory ids must be comma-separated UUIDs") from exc
    return parsed


@router.get("/versions", response_model=MemoryVersionBatchOut)
def list_memory_versions_batch(
    ids: str = Query(
        default="",
        description=(
            "Comma-separated memory ids, at most 100. Ids the caller does not own are "
            "omitted from the response rather than reported as errors."
        ),
    ),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Version histories for several memories in one request.

    Only the caller's own memories appear as keys; a requested id that is missing
    from `versions` is either not theirs or does not exist, and the response does
    not distinguish those cases.
    """
    histories = memory_service.list_memory_versions_batch(
        session, user_id=user.id, memory_ids=_parse_memory_ids(ids)
    )
    return {"versions": histories}


@router.get("/{memory_id}/versions", response_model=list[MemoryVersionOut])
def list_memory_versions(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Inspect source-preserving revisions and conflict-resolution events."""
    return memory_service.list_memory_versions(
        session,
        user_id=user.id,
        memory_id=memory_id,
    )


@router.get("/{memory_id}", response_model=MemoryOut)
def get_memory(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    return memory_service.get_memory(session, user_id=user.id, memory_id=memory_id)


@router.patch("/{memory_id}", response_model=MemoryOut)
def update_memory(
    memory_id: uuid.UUID,
    payload: MemoryUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    return memory_service.update_memory(
        session,
        user_id=user.id,
        memory_id=memory_id,
        changes=payload.model_dump(exclude_unset=True),
    )


@router.post("/{memory_id}/dispute", response_model=MemoryConflictOut)
def flag_memory_conflict(
    memory_id: uuid.UUID,
    payload: MemoryConflictRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Let the user explicitly flag two same-type memories as conflicting."""
    memory, related = memory_service.flag_memory_conflict(
        session,
        user_id=user.id,
        memory_id=memory_id,
        related_memory_id=payload.related_memory_id,
    )
    return {"memory": memory, "related_memory": related}


@router.post("/{memory_id}/resolve-conflict", response_model=MemoryConflictOut)
def resolve_memory_conflict(
    memory_id: uuid.UUID,
    payload: MemoryConflictResolutionRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Confirm both disputed memories or supersede the related record."""
    memory, related = memory_service.resolve_memory_conflict(
        session,
        user_id=user.id,
        memory_id=memory_id,
        related_memory_id=payload.related_memory_id,
        resolution=payload.resolution,
    )
    return {"memory": memory, "related_memory": related}


@router.post("/{memory_id}/confirm", response_model=MemoryOut)
def confirm_memory(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    return memory_service.confirm_memory(session, user_id=user.id, memory_id=memory_id)


@router.delete("/{memory_id}", response_model=MessageResponse)
def delete_memory(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    memory_service.delete_memory(session, user_id=user.id, memory_id=memory_id)
    return MessageResponse(message="memory deleted")

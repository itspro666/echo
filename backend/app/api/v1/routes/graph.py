"""Knowledge graph: entities and the relationships between them.

Only relationships that exist in the database are returned; nothing is inferred
for display.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.models.account import User
from app.models.memory import MemoryEntity, MemoryRelationship

router = APIRouter(prefix="/graph", tags=["graph"])


@router.get("")
def get_graph(
    limit: int = Query(default=200, ge=1, le=1000),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    entities = session.scalars(
        select(MemoryEntity).where(MemoryEntity.user_id == user.id).limit(limit)
    ).all()
    # Both endpoints must belong to the caller, not just the edge: an edge whose
    # owner disagrees with its entities would otherwise hand out another user's
    # entity id.
    owned_entities = select(MemoryEntity.id).where(MemoryEntity.user_id == user.id)
    relationships = session.scalars(
        select(MemoryRelationship)
        .where(
            MemoryRelationship.user_id == user.id,
            MemoryRelationship.source_entity_id.in_(owned_entities),
            MemoryRelationship.target_entity_id.in_(owned_entities),
        )
        .limit(limit * 2)
    ).all()
    return {
        "nodes": [
            {
                "id": str(entity.id),
                "label": entity.name,
                "type": entity.entity_type,
                "description": entity.description,
            }
            for entity in entities
        ],
        "edges": [
            {
                "id": str(relationship.id),
                "source": str(relationship.source_entity_id),
                "target": str(relationship.target_entity_id),
                "type": relationship.relationship_type,
                "confidence": relationship.confidence_score,
            }
            for relationship in relationships
        ],
    }

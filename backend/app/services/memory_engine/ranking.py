"""Ranking and filtering of retrieved memories."""

from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.services.memory_engine.scoring import retrieval_score


@dataclass
class MemoryCandidate:
    """A memory plus the signals needed to rank it."""

    id: str
    content: str
    memory_type: str
    created_at: datetime
    importance: float = 0.5
    confidence: float = 0.5
    similarity: float = 0.0
    state: str = "active"
    verification_status: str = "ai_extracted"
    tags: list[str] = field(default_factory=list)
    score: float = 0.0


def rank_memories(
    candidates: list[MemoryCandidate],
    *,
    limit: int = 5,
    min_confidence: float = 0.35,
    min_importance: float = 0.25,
    now: datetime | None = None,
) -> list[MemoryCandidate]:
    """Filter to usable memories, score them, and return the best `limit`."""
    now = now or datetime.now(timezone.utc)
    usable = [
        candidate
        for candidate in candidates
        if candidate.state == "active"
        and candidate.confidence >= min_confidence
        and candidate.importance >= min_importance
    ]
    for candidate in usable:
        candidate.score = retrieval_score(
            similarity=candidate.similarity,
            created_at=candidate.created_at,
            importance=candidate.importance,
            confidence=candidate.confidence,
            now=now,
        )
    usable.sort(key=lambda item: item.score, reverse=True)
    return usable[:limit]


def deduplicate(candidates: list[MemoryCandidate], *, threshold: float = 0.92) -> list[MemoryCandidate]:
    """Drop near-identical memories, keeping the highest scoring one.

    Similarity here is a token Jaccard estimate, used when an embedding is not
    available; the embedding path is handled in the service layer.
    """
    kept: list[MemoryCandidate] = []
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        if all(jaccard(candidate.content, other.content) < threshold for other in kept):
            kept.append(candidate)
    return kept


def jaccard(left: str, right: str) -> float:
    """Token overlap between two strings, in [0, 1]."""
    a = {token for token in left.lower().split() if len(token) > 2}
    b = {token for token in right.lower().split() if len(token) > 2}
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)

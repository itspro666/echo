"""Ranking and filtering of retrieved memories."""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.services.memory_engine.scoring import retrieval_score


_TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
_NEGATION_PATTERN = re.compile(
    r"\b(?:not|never|no|cannot|can't|cant|don't|dont|doesn't|doesnt|"
    r"isn't|isnt|won't|wont|without|neither|nor)\b"
)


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


def deduplicate(
    candidates: list[MemoryCandidate], *, threshold: float = 0.92
) -> list[MemoryCandidate]:
    """Suppress near-identical candidates without erasing stored records.

    Only candidates of the same memory type can collapse. Conflicting polarity
    is treated as meaningful history, not a duplicate.
    """
    kept: list[MemoryCandidate] = []
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        duplicate = any(
            candidate.memory_type == other.memory_type
            and is_duplicate_content(
                candidate.content,
                other.content,
                threshold=threshold,
            )
            for other in kept
        )
        if not duplicate:
            kept.append(candidate)
    return kept


def is_duplicate_content(
    left: str,
    right: str,
    *,
    threshold: float = 0.92,
    semantic_similarity: float | None = None,
) -> bool:
    """Apply the shared conservative duplicate rule used by writes and reads.

    Exact normalized text and very-high lexical overlap are sufficient. A
    semantic match is accepted only when there is also meaningful lexical
    overlap. Contrasting negation is always preserved as a separate memory.
    """
    left_normalized = normalize_memory_text(left)
    right_normalized = normalize_memory_text(right)
    if not left_normalized or not right_normalized:
        return False
    if left_normalized == right_normalized:
        return True
    if bool(_NEGATION_PATTERN.search(left.lower())) != bool(
        _NEGATION_PATTERN.search(right.lower())
    ):
        return False

    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    if len(left_tokens) < 2 or len(right_tokens) < 2:
        return False

    lexical_similarity = jaccard(left, right)
    if lexical_similarity >= threshold:
        return True
    return (
        semantic_similarity is not None
        and semantic_similarity >= threshold
        and lexical_similarity >= 0.55
    )


def normalize_memory_text(content: str) -> str:
    """Normalize casing and punctuation for exact duplicate checks."""
    return " ".join(_tokens(content))


def _tokens(content: str) -> set[str]:
    normalized = content.lower().replace("’", "'")
    return {
        token
        for token in _TOKEN_PATTERN.findall(normalized)
        if len(token) > 2
    }


def jaccard(left: str, right: str) -> float:
    """Token overlap between two strings, in [0, 1]."""
    a = _tokens(left)
    b = _tokens(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)

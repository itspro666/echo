"""Ranking and filtering of retrieved memories."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.services.memory_engine.scoring import retrieval_score


_STOP_WORDS = {
    "a",
    "am",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "been",
    "being",
    "but",
    "by",
    "for",
    "from",
    "had",
    "has",
    "have",
    "he",
    "her",
    "here",
    "him",
    "his",
    "i",
    "if",
    "in",
    "into",
    "is",
    "it",
    "its",
    "me",
    "my",
    "of",
    "on",
    "or",
    "our",
    "she",
    "so",
    "that",
    "the",
    "their",
    "them",
    "there",
    "they",
    "this",
    "to",
    "us",
    "was",
    "we",
    "were",
    "what",
    "when",
    "where",
    "which",
    "who",
    "will",
    "with",
    "you",
    "your",
}
_NEGATION_WORDS = {
    "cannot",
    "can't",
    "cant",
    "don't",
    "dont",
    "doesn't",
    "doesnt",
    "isn't",
    "isnt",
    "never",
    "neither",
    "no",
    "nor",
    "not",
    "without",
    "won't",
    "wont",
}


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
    now = now or datetime.now(UTC)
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


def deduplicate(candidates: list[MemoryCandidate]) -> list[MemoryCandidate]:
    """Suppress exact token-equivalent candidates without erasing stored records.

    Only candidates of the same memory type can collapse. Matching is
    intentionally conservative: differing content-bearing tokens are retained
    as separate history until a reviewed consolidation policy exists.
    """
    kept: list[MemoryCandidate] = []
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        duplicate = any(
            candidate.memory_type == other.memory_type
            and is_duplicate_content(candidate.content, other.content)
            for other in kept
        )
        if not duplicate:
            kept.append(candidate)
    return kept


def is_duplicate_content(left: str, right: str) -> bool:
    """Match only the same content-bearing tokens and preserve negated facts."""
    left_normalized = normalize_memory_text(left)
    right_normalized = normalize_memory_text(right)
    if not left_normalized or not right_normalized:
        return False
    if bool(_NEGATION_WORDS.intersection(_tokens(left))) != bool(
        _NEGATION_WORDS.intersection(_tokens(right))
    ):
        return False
    return left_normalized == right_normalized


def normalize_memory_text(content: str) -> str:
    """Return a stable ordered-token representation for duplicate comparison."""
    return " ".join(_tokens(content))


def _tokens(content: str) -> list[str]:
    normalized = content.lower().replace("’", "'")
    cleaned = "".join(
        character if character.isalnum() or character == "'" else " "
        for character in normalized
    )
    return [token for token in cleaned.split() if token not in _STOP_WORDS]

def jaccard(left: str, right: str) -> float:
    """Token overlap between two strings, in [0, 1]."""
    a = set(_tokens(left))
    b = set(_tokens(right))
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)

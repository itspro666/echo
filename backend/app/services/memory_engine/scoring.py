"""Pure scoring functions used by the memory engine.

These are deliberately free of database access so they can be unit tested and
reasoned about: a memory's retrieval score is a weighted blend of similarity,
recency, importance and confidence.
"""

import math
from datetime import datetime, timezone

DEFAULT_WEIGHTS = {
    "similarity": 0.55,
    "recency": 0.15,
    "importance": 0.20,
    "confidence": 0.10,
}

HALF_LIFE_DAYS = 90.0


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def recency_score(created_at: datetime, *, now: datetime | None = None,
                  half_life_days: float = HALF_LIFE_DAYS) -> float:
    """Exponential decay: a memory loses half its recency weight every 90 days."""
    now = now or datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    age_days = max(0.0, (now - created_at).total_seconds() / 86400.0)
    return clamp(math.exp(-age_days / half_life_days))


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Cosine similarity, returning 0.0 for a zero-length vector."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def retrieval_score(
    *,
    similarity: float,
    created_at: datetime,
    importance: float,
    confidence: float,
    weights: dict | None = None,
    now: datetime | None = None,
) -> float:
    """Blend the four signals into one number in [0, 1]."""
    weights = weights or DEFAULT_WEIGHTS
    return clamp(
        weights["similarity"] * clamp(similarity)
        + weights["recency"] * recency_score(created_at, now=now)
        + weights["importance"] * clamp(importance)
        + weights["confidence"] * clamp(confidence)
    )

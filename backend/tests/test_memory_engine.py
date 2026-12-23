"""Scoring, ranking, deduplication and extraction rules."""

from datetime import UTC, datetime, timedelta

from app.services.memory_engine.extraction import classify, confidence_for_verification
from app.services.memory_engine.ranking import (
    MemoryCandidate,
    deduplicate,
    is_duplicate_content,
    jaccard,
    rank_memories,
)
from app.services.memory_engine.scoring import cosine_similarity, recency_score, retrieval_score

NOW = datetime(2026, 12, 22, tzinfo=UTC)


def candidate(**overrides) -> MemoryCandidate:
    defaults = {
        "id": "1",
        "content": "I am learning Python to become a backend developer",
        "memory_type": "goal",
        "created_at": NOW - timedelta(days=10),
        "importance": 0.8,
        "confidence": 0.9,
        "similarity": 0.7,
    }
    defaults.update(overrides)
    return MemoryCandidate(**defaults)


def test_recency_decays_by_half_life():
    fresh = recency_score(NOW, now=NOW)
    old = recency_score(NOW - timedelta(days=90), now=NOW)
    assert fresh == 1.0
    assert abs(old - 0.3679) < 0.01


def test_recency_never_goes_negative():
    assert recency_score(NOW - timedelta(days=5000), now=NOW) >= 0.0


def test_cosine_similarity_bounds():
    assert cosine_similarity([1, 0], [1, 0]) == 1.0
    assert cosine_similarity([1, 0], [0, 1]) == 0.0
    assert cosine_similarity([], []) == 0.0
    assert cosine_similarity([1, 2], [1, 2, 3]) == 0.0


def test_retrieval_score_is_bounded():
    score = retrieval_score(
        similarity=1.0, created_at=NOW, importance=1.0, confidence=1.0, now=NOW
    )
    assert 0.0 <= score <= 1.0
    assert score > 0.95


def test_ranking_filters_low_confidence_and_importance():
    weak = candidate(id="weak", confidence=0.1)
    minor = candidate(id="minor", importance=0.05)
    strong = candidate(id="strong")
    ranked = rank_memories([weak, minor, strong], now=NOW)
    assert [item.id for item in ranked] == ["strong"]


def test_ranking_respects_limit_and_order():
    items = [candidate(id=str(i), similarity=i / 10) for i in range(1, 8)]
    ranked = rank_memories(items, limit=3, now=NOW)
    assert len(ranked) == 3
    assert ranked[0].score >= ranked[-1].score


def test_ranking_ignores_non_active_states():
    archived = candidate(id="archived", state="archived")
    assert rank_memories([archived], now=NOW) == []


def test_jaccard_and_dedup():
    assert jaccard("python backend developer", "python backend developer") == 1.0
    assert jaccard("python", "rust") == 0.0
    first = candidate(id="a", content="I am learning Python for backend work")
    second = candidate(id="b", content="I am learning Python for backend work")
    third = candidate(id="c", content="My favourite food is biryani")
    kept = deduplicate([first, second, third])
    assert len(kept) == 2


def test_dedup_only_collapses_same_memory_type():
    first = candidate(id="a", memory_type="goal")
    second = candidate(id="b", memory_type="knowledge")
    assert len(deduplicate([first, second])) == 2


def test_dedup_preserves_negated_or_conflicting_history():
    positive = candidate(id="positive", content="I like learning Python")
    negative = candidate(id="negative", content="I do not like learning Python")
    assert len(deduplicate([positive, negative])) == 2
    assert not is_duplicate_content(
        "I like learning Python",
        "I do not like learning Python",
    )


def test_dedup_preserves_changed_values():
    delhi = candidate(id="delhi", content="I currently live in Delhi")
    bengaluru = candidate(id="bengaluru", content="I currently live in Bengaluru")
    assert len(deduplicate([delhi, bengaluru])) == 2


def test_duplicate_rule_normalizes_case_and_punctuation():
    assert is_duplicate_content(
        "I prefer practical coding examples!",
        "i prefer practical coding examples",
    )


def test_duplicate_rule_preserves_numeric_values_and_short_terms():
    assert not is_duplicate_content("I am 18 years old", "I am 22 years old")
    assert not is_duplicate_content("I work with AI systems", "I work with ML systems")


def test_duplicate_rule_preserves_word_order():
    assert not is_duplicate_content(
        "I visited Delhi before Bengaluru",
        "I visited Bengaluru before Delhi",
    )


def test_duplicate_rule_preserves_prepositions():
    assert not is_duplicate_content("I work in Delhi", "I work on Delhi")


def test_nearby_but_changed_tokens_are_not_automatically_merged():
    assert not is_duplicate_content(
        "I prefer practical coding examples",
        "I prefer hands-on coding examples",
    )


def test_extraction_ignores_small_talk():
    assert classify("hi").worth_remembering is False
    assert classify("thanks!").worth_remembering is False
    assert classify("ok").worth_remembering is False


def test_extraction_ignores_third_person_text():
    assert classify("The weather in Delhi is pleasant today").worth_remembering is False


def test_extraction_classifies_goal_and_preference():
    goal = classify("My long-term goal is to become a software architect")
    assert goal.worth_remembering is True
    assert goal.memory_type == "goal"
    assert goal.importance >= 0.8

    preference = classify("I prefer learning through practical coding examples")
    assert preference.memory_type == "preference"


def test_extraction_classifies_progress_and_decision():
    progress = classify("I completed the Python fundamentals course yesterday")
    assert progress.memory_type == "learning_progress"
    decision = classify("I decided to use Postgres for the new project")
    assert decision.memory_type == "decision"


def test_confirmed_memories_outrank_ai_extracted():
    assert confidence_for_verification("user_confirmed", 0.4) == 1.0
    assert confidence_for_verification("ai_extracted", 0.4) == 0.4
    assert confidence_for_verification("disputed", 0.9) == 0.2

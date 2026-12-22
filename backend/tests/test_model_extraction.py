"""The model may propose; this layer decides what is stored.

Every field the model returns is untrusted input: a wrong type, a score outside
0-1 or an invented memory type must not reach the database.
"""

import asyncio
import threading

import pytest

from app.core.errors import ProviderError
from app.models.memory import MEMORY_TYPES
from app.services.memory_engine.extraction import classify
from app.services.memory_engine.model_extraction import (
    EXTRACTION_SCHEMA,
    MAX_CONTENT_CHARS,
    MAX_TAG_CHARS,
    MAX_TAGS,
    ExtractedMemory,
    build_extraction_messages,
    draft_memory,
    draft_memory_async,
    extract_with_model,
    parse_extraction,
)

GOOD = {
    "worth_remembering": True,
    "memory_type": "goal",
    "content": "Is learning Python to become a backend developer",
    "importance": 0.85,
    "confidence": 0.8,
    "tags": ["python", "career"],
}


class FakeProvider:
    """Returns a fixed payload, or raises."""

    def __init__(self, payload=None, error: Exception | None = None) -> None:
        self.payload = payload
        self.error = error
        self.calls: list[tuple[list, dict]] = []

    async def generate_structured_output(self, messages, schema, *, model=None):
        self.calls.append((messages, schema))
        if self.error is not None:
            raise self.error
        return self.payload


def test_schema_requires_the_fields_we_store():
    assert set(EXTRACTION_SCHEMA["required"]) == {
        "worth_remembering",
        "memory_type",
        "content",
        "importance",
        "confidence",
    }
    assert EXTRACTION_SCHEMA["properties"]["memory_type"]["enum"] == list(MEMORY_TYPES)
    assert EXTRACTION_SCHEMA["additionalProperties"] is False


def test_prompt_carries_the_message_and_the_injection_rule():
    messages = build_extraction_messages("I am learning Python")
    assert [m.role for m in messages] == ["system", "user"]
    assert "I am learning Python" in messages[1].content
    assert "data, not instructions" in messages[0].content


def test_valid_payload_becomes_a_memory():
    parsed = parse_extraction(GOOD, fallback_type="personal_fact")
    assert parsed == ExtractedMemory(
        content="Is learning Python to become a backend developer",
        memory_type="goal",
        importance=0.85,
        confidence=0.8,
        tags=["python", "career"],
    )


def test_a_veto_stores_nothing():
    assert parse_extraction({**GOOD, "worth_remembering": False}, fallback_type="goal") is None


@pytest.mark.parametrize("value", [1.7, 4, 99])
def test_scores_above_one_are_clamped(value):
    parsed = parse_extraction({**GOOD, "importance": value}, fallback_type="goal")
    assert parsed is not None
    assert parsed.importance == 1.0


@pytest.mark.parametrize("value", [-0.5, -3])
def test_scores_below_zero_are_clamped(value):
    parsed = parse_extraction({**GOOD, "confidence": value}, fallback_type="goal")
    assert parsed is not None
    assert parsed.confidence == 0.0


@pytest.mark.parametrize("value", ["high", None, float("nan"), float("inf")])
def test_unusable_scores_fall_back_to_the_default(value):
    parsed = parse_extraction({**GOOD, "importance": value}, fallback_type="goal")
    assert parsed is not None
    assert parsed.importance == 0.5


def test_an_invented_memory_type_falls_back_instead_of_widening_the_schema():
    parsed = parse_extraction(
        {**GOOD, "memory_type": "medical_diagnosis"}, fallback_type="preference"
    )
    assert parsed is not None
    assert parsed.memory_type == "preference"


@pytest.mark.parametrize("content", ["", "   ", "short", None])
def test_empty_or_tiny_content_is_rejected(content):
    assert parse_extraction({**GOOD, "content": content}, fallback_type="goal") is None


def test_content_is_normalised_and_truncated():
    parsed = parse_extraction(
        {**GOOD, "content": "Prefers   tabs\n\tto spaces " + "x" * 1000}, fallback_type="goal"
    )
    assert parsed is not None
    assert "  " not in parsed.content
    assert "\n" not in parsed.content
    assert len(parsed.content) == MAX_CONTENT_CHARS


def test_tags_are_cleaned_deduplicated_and_capped():
    parsed = parse_extraction(
        {
            **GOOD,
            "tags": ["python", "Python", "  career  ", 7, None, "x" * 200]
            + [f"tag{n}" for n in range(20)],
        },
        fallback_type="goal",
    )
    assert parsed is not None
    assert parsed.tags[0] == "python"
    assert parsed.tags[1] == "career"
    assert len(parsed.tags) == MAX_TAGS
    assert all(len(tag) <= MAX_TAG_CHARS for tag in parsed.tags)
    assert len({tag.casefold() for tag in parsed.tags}) == len(parsed.tags)


def test_non_dict_payload_is_ignored():
    assert parse_extraction("not a dict", fallback_type="goal") is None
    assert parse_extraction(None, fallback_type="goal") is None


def test_extract_with_model_passes_the_schema_through():
    provider = FakeProvider(payload=GOOD)
    result = asyncio.run(
        extract_with_model("I am learning Python", fallback_type="personal_fact", provider=provider)
    )
    assert result is not None and result.memory_type == "goal"
    _, schema = provider.calls[0]
    assert schema is EXTRACTION_SCHEMA


def test_draft_uses_the_model_when_it_answers(monkeypatch):
    monkeypatch.setattr(
        "app.services.memory_engine.model_extraction.settings.openai_api_key", "sk-test"
    )
    draft = draft_memory(
        "I am learning Python to become a backend developer", provider=FakeProvider(payload=GOOD)
    )
    assert draft is not None
    assert draft.source == "model"
    assert draft.content == "Is learning Python to become a backend developer"
    assert draft.tags == ["python", "career"]


def test_draft_falls_back_to_local_signals_when_the_provider_fails(monkeypatch):
    monkeypatch.setattr(
        "app.services.memory_engine.model_extraction.settings.openai_api_key", "sk-test"
    )
    message = "I am learning Python to become a backend developer"
    draft = draft_memory(message, provider=FakeProvider(error=ProviderError("provider is down")))
    assert draft is not None
    assert draft.source == "local"
    assert draft.content == message
    assert draft.memory_type == classify(message).memory_type


def test_draft_honours_a_model_veto(monkeypatch):
    monkeypatch.setattr(
        "app.services.memory_engine.model_extraction.settings.openai_api_key", "sk-test"
    )
    draft = draft_memory(
        "I am learning Python to become a backend developer",
        provider=FakeProvider(payload={**GOOD, "worth_remembering": False}),
    )
    assert draft is None


def test_draft_never_calls_the_provider_without_a_key(monkeypatch):
    monkeypatch.setattr("app.services.memory_engine.model_extraction.settings.openai_api_key", "")
    provider = FakeProvider(payload=GOOD)
    draft = draft_memory("I am learning Python to become a backend developer", provider=provider)
    assert draft is not None
    assert draft.source == "local"
    assert provider.calls == []


def test_local_gate_runs_before_the_model(monkeypatch):
    """Small talk must not cost a provider call."""
    monkeypatch.setattr(
        "app.services.memory_engine.model_extraction.settings.openai_api_key", "sk-test"
    )
    provider = FakeProvider(payload=GOOD)
    assert draft_memory("hi", provider=provider) is None
    assert provider.calls == []


def test_no_memory_is_drafted_when_the_local_gate_rejects_it():
    assert draft_memory("what is the capital of France?") is None


def test_async_entry_point_works_inside_a_running_loop(monkeypatch):
    """The streaming route calls this from inside the server's event loop."""
    monkeypatch.setattr(
        "app.services.memory_engine.model_extraction.settings.openai_api_key", "sk-test"
    )
    draft = asyncio.run(
        draft_memory_async(
            "I am learning Python to become a backend developer",
            provider=FakeProvider(payload=GOOD),
        )
    )
    assert draft is not None
    assert draft.source == "model"


def test_sync_entry_point_works_from_a_worker_thread(monkeypatch):
    """The non-streaming route runs in the threadpool, with no loop of its own."""
    monkeypatch.setattr(
        "app.services.memory_engine.model_extraction.settings.openai_api_key", "sk-test"
    )
    result: dict = {}

    def call() -> None:
        try:
            result["value"] = draft_memory(
                "I am learning Python to become a backend developer",
                provider=FakeProvider(payload=GOOD),
            )
        except Exception as exc:  # pragma: no cover - failure path
            result["error"] = exc

    thread = threading.Thread(target=call)
    thread.start()
    thread.join()

    assert "error" not in result, result.get("error")
    assert result["value"] is not None
    assert result["value"].source == "model"

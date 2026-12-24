"""The local Ollama provider: requests it sends, and what it refuses to accept.

Every test here uses a mock HTTP transport, so they verify ECHO's half of the
conversation — the payload it builds and how it treats the answer — and **not**
that a real model answered. Real inference is reported separately in the PR and
in docs/OPERATIONS.md; it needs an Ollama server, which CI does not have.
"""

import asyncio
import json

import httpx
import pytest

from app.core.config import Settings, settings
from app.core.errors import ProviderError
from app.providers import ollama_provider
from app.providers.base import ChatMessage
from app.providers.limits import MAX_OUTPUT_LIMIT, TASK_OUTPUT_LIMITS, output_limit
from app.providers.ollama_provider import OllamaEmbeddingProvider, OllamaProvider
from app.providers.registry import get_ai_provider, get_embedding_provider, provider_is_ready

MESSAGES = [ChatMessage(role="user", content="I live in Bengaluru and I am learning Rust.")]
EXTRACTION_SCHEMA = {
    "type": "object",
    "required": ["memories"],
    "properties": {"memories": {"type": "array"}},
}


class Recorder:
    """A mock Ollama server that records every request it is given."""

    def __init__(
        self, responses: list[httpx.Response] | None = None, *, default: dict | None = None
    ):
        self.requests: list[dict] = []
        self.responses = list(responses or [])
        self.default = default if default is not None else chat_response("ok")
        self.override = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(
            {"path": request.url.path, "body": json.loads(request.content or b"{}")}
        )
        if self.override is not None:
            return self.override(request)
        if self.responses:
            return self.responses.pop(0)
        return httpx.Response(200, json=self.default)

    def client(self, **kwargs) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler), **kwargs)


class FakeHttpx:
    """Stands in for the httpx module inside the provider, leaving httpx itself alone."""

    def __init__(self, factory):
        self.AsyncClient = factory
        self.HTTPError = httpx.HTTPError
        self.ConnectError = httpx.ConnectError
        self.TimeoutException = httpx.TimeoutException


def chat_response(content: str, *, thinking: str | None = None, done_reason: str = "stop"):
    message: dict = {"role": "assistant", "content": content}
    if thinking is not None:
        message["thinking"] = thinking
    return {
        "model": "qwen3.5:4b",
        "message": message,
        "done": True,
        "done_reason": done_reason,
        "prompt_eval_count": 12,
        "eval_count": 7,
    }


@pytest.fixture
def recorder(monkeypatch):
    def install(*args, **kwargs) -> Recorder:
        rec = Recorder(*args, **kwargs)
        monkeypatch.setattr(ollama_provider, "httpx", FakeHttpx(rec.client))
        monkeypatch.setattr(ollama_provider, "RETRY_DELAY_SECONDS", 0)
        return rec

    return install


def run(coro):
    return asyncio.run(coro)


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #


def test_local_ollama_is_the_default_provider():
    defaults = Settings()

    assert defaults.ai_provider == "ollama"
    assert defaults.ollama_base_url == "http://localhost:11434"
    assert defaults.ollama_extraction_model == "qwen3.5:4b"
    assert defaults.ollama_embedding_model == "nomic-embed-text:latest"
    assert defaults.embedding_dimensions == 768


def test_the_registry_resolves_both_providers():
    assert isinstance(get_ai_provider("ollama"), OllamaProvider)
    assert isinstance(get_embedding_provider("ollama"), OllamaEmbeddingProvider)
    # OpenAI stays available for anyone who configures it.
    assert type(get_ai_provider("openai")).__name__ == "OpenAIProvider"
    assert type(get_embedding_provider("openai")).__name__ == "OpenAIEmbeddingProvider"


def test_an_unknown_provider_is_refused_with_the_supported_list():
    with pytest.raises(ProviderError) as caught:
        get_ai_provider("someone-else")

    assert "ollama" in caught.value.details["supported"]


def test_the_local_provider_needs_no_openai_key(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "openai_api_key", "")

    assert provider_is_ready() is True

    monkeypatch.setattr(settings, "ai_provider", "openai")
    assert provider_is_ready() is False
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    assert provider_is_ready() is True


# --------------------------------------------------------------------------- #
# Chat requests
# --------------------------------------------------------------------------- #


def test_a_chat_request_carries_the_model_and_no_streaming(recorder):
    rec = recorder(default=chat_response("Hello"))
    provider = OllamaProvider(base_url="http://localhost:11434", model="qwen3.5:4b")

    result = run(provider.generate_response(MESSAGES))

    request = rec.requests[0]
    assert request["path"] == "/api/chat"
    assert request["body"]["model"] == "qwen3.5:4b"
    assert request["body"]["stream"] is False
    assert request["body"]["messages"] == [{"role": "user", "content": MESSAGES[0].content}]
    assert result.text == "Hello"
    assert result.model == "qwen3.5:4b"
    assert result.usage.total_tokens == 19


def test_thinking_is_disabled_on_every_chat_request(recorder):
    rec = recorder(default=chat_response(json.dumps({"memories": []})))
    provider = OllamaProvider()

    run(provider.generate_response(MESSAGES))
    run(provider.generate_structured_output(MESSAGES, EXTRACTION_SCHEMA))

    assert [request["body"]["think"] for request in rec.requests] == [False, False]


def test_a_server_that_refuses_think_gets_one_retry_without_it(recorder):
    rec = recorder(
        responses=[
            httpx.Response(400, json={"error": "qwen3.5:4b does not support thinking"}),
            httpx.Response(200, json=chat_response("Hello")),
            httpx.Response(200, json=chat_response("Again")),
        ]
    )
    provider = OllamaProvider()

    first = run(provider.generate_response(MESSAGES))
    second = run(provider.generate_response(MESSAGES))

    assert first.text == "Hello"
    assert second.text == "Again"
    assert "think" in rec.requests[0]["body"]
    assert "think" not in rec.requests[1]["body"]
    # Remembered: the third call does not try `think` again.
    assert "think" not in rec.requests[2]["body"]


def test_the_thinking_field_is_never_used_or_returned(recorder, caplog):
    recorder(default=chat_response("The answer", thinking="SECRET-REASONING-TOKEN"))
    provider = OllamaProvider()

    result = run(provider.generate_response(MESSAGES))

    assert result.text == "The answer"
    assert "SECRET-REASONING-TOKEN" not in json.dumps(result.__dict__, default=str)
    assert "SECRET-REASONING-TOKEN" not in caplog.text


def test_a_response_with_only_thinking_is_refused_without_echoing_it(recorder, caplog):
    recorder(default=chat_response("", thinking="SECRET-REASONING-TOKEN"))
    provider = OllamaProvider()

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_response(MESSAGES))

    assert "internal reasoning" in str(caught.value)
    assert "SECRET-REASONING-TOKEN" not in str(caught.value)
    assert "SECRET-REASONING-TOKEN" not in caplog.text


# --------------------------------------------------------------------------- #
# Output limits
# --------------------------------------------------------------------------- #


def test_each_task_has_its_own_default_limit(recorder):
    rec = recorder(default=chat_response(json.dumps({"memories": []})))
    provider = OllamaProvider()

    run(provider.generate_response(MESSAGES))
    run(provider.generate_response(MESSAGES, task="long_summary"))
    run(provider.generate_structured_output(MESSAGES, EXTRACTION_SCHEMA))

    limits = [request["body"]["options"]["num_predict"] for request in rec.requests]
    assert limits == [
        TASK_OUTPUT_LIMITS["response"],
        TASK_OUTPUT_LIMITS["long_summary"],
        TASK_OUTPUT_LIMITS["extraction"],
    ]


def test_an_explicit_limit_overrides_the_task_default(recorder):
    rec = recorder(default=chat_response("ok"))
    provider = OllamaProvider()

    run(provider.generate_response(MESSAGES, task="response", max_tokens=40))

    assert rec.requests[0]["body"]["options"]["num_predict"] == 40


def test_a_limit_cannot_be_unbounded_or_negative():
    assert output_limit("extraction") == 256
    assert output_limit("classification") == 128
    assert output_limit(override=10_000) == MAX_OUTPUT_LIMIT
    with pytest.raises(ValueError):
        output_limit(override=0)


def test_temperature_is_sent_as_a_generation_option(recorder):
    rec = recorder(default=chat_response("ok"))
    provider = OllamaProvider()

    run(provider.generate_response(MESSAGES, temperature=0.2))

    assert rec.requests[0]["body"]["options"]["temperature"] == 0.2


# --------------------------------------------------------------------------- #
# Structured output
# --------------------------------------------------------------------------- #


def test_structured_output_asks_for_json_and_returns_the_object(recorder):
    payload = {"memories": [{"content": "Lives in Bengaluru"}]}
    rec = recorder(default=chat_response(json.dumps(payload)))
    provider = OllamaProvider()

    result = run(provider.generate_structured_output(MESSAGES, EXTRACTION_SCHEMA))

    request = rec.requests[0]["body"]
    assert request["format"] == "json"
    assert request["options"]["temperature"] == 0.0
    assert "memories" in request["messages"][0]["content"]
    assert result == payload


def test_malformed_json_from_the_model_is_a_provider_error(recorder):
    recorder(default=chat_response("here you go: not json at all"))
    provider = OllamaProvider()

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_structured_output(MESSAGES, EXTRACTION_SCHEMA))

    assert "malformed JSON" in str(caught.value)


def test_json_that_is_not_an_object_is_refused(recorder):
    recorder(default=chat_response("[1, 2, 3]"))
    provider = OllamaProvider()

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_structured_output(MESSAGES, EXTRACTION_SCHEMA))

    assert "not an object" in str(caught.value)


def test_a_response_missing_a_required_field_is_refused(recorder):
    recorder(default=chat_response(json.dumps({"unexpected": []})))
    provider = OllamaProvider()

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_structured_output(MESSAGES, EXTRACTION_SCHEMA))

    assert caught.value.details["missing"] == ["memories"]


def test_extraction_validates_and_deduplicates_what_the_model_returns(recorder):
    from app.services.memory_engine.extraction import extract_structured_memories

    duplicate = {
        "content": "Lives in Bengaluru",
        "memory_type": "personal_fact",
        "importance": 0.8,
        "confidence": 0.7,
        "evidence": "I live in Bengaluru",
        "tags": ["city"],
    }
    recorder(default=chat_response(json.dumps({"memories": [duplicate, dict(duplicate)]})))
    provider = OllamaProvider()

    extracted = run(extract_structured_memories(provider, "I live in Bengaluru."))

    assert len(extracted) == 1
    assert extracted[0].content == "Lives in Bengaluru"


# --------------------------------------------------------------------------- #
# Failure handling
# --------------------------------------------------------------------------- #


def test_an_unreachable_ollama_is_reported_clearly_and_not_retried(recorder):
    rec = recorder()

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    rec.override = refuse
    provider = OllamaProvider(base_url="http://localhost:11434")

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_response(MESSAGES))

    assert "not reachable" in str(caught.value)
    assert "11434" in str(caught.value)
    assert len(rec.requests) == 1


def test_a_missing_model_names_the_model_and_the_pull_command(recorder):
    recorder(
        responses=[
            httpx.Response(
                404, json={"error": "model 'qwen3.5:4b' not found, try pulling it first"}
            )
        ]
    )
    provider = OllamaProvider(model="qwen3.5:4b")

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_response(MESSAGES))

    assert "ollama pull qwen3.5:4b" in str(caught.value)


def test_a_timeout_is_retried_three_times_then_reported(recorder):
    attempts = {"count": 0}
    rec = recorder()

    def slow(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        raise httpx.ReadTimeout("too slow", request=request)

    rec.override = slow
    provider = OllamaProvider()

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_response(MESSAGES))

    assert "could not complete" in str(caught.value)
    assert attempts["count"] == ollama_provider.ATTEMPTS


def test_a_server_error_is_retried_and_then_succeeds(recorder):
    rec = recorder(
        responses=[
            httpx.Response(503, json={"error": "loading model"}),
            httpx.Response(200, json=chat_response("ready now")),
        ]
    )
    provider = OllamaProvider()

    result = run(provider.generate_response(MESSAGES))

    assert result.text == "ready now"
    assert len(rec.requests) == 2


# --------------------------------------------------------------------------- #
# Embeddings
# --------------------------------------------------------------------------- #


def test_an_embedding_request_uses_the_embed_endpoint_and_batches(recorder):
    rec = recorder(
        default={"model": "nomic-embed-text:latest", "embeddings": [[0.1] * 768, [0.2] * 768]}
    )
    provider = OllamaEmbeddingProvider()

    vectors = run(provider.generate_batch_embeddings(["one", "two"]))

    request = rec.requests[0]
    assert request["path"] == "/api/embed"
    assert request["body"] == {"model": "nomic-embed-text:latest", "input": ["one", "two"]}
    assert len(vectors) == 2
    assert all(len(vector) == 768 for vector in vectors)


def test_an_empty_batch_makes_no_request(recorder):
    rec = recorder()
    provider = OllamaEmbeddingProvider()

    assert run(provider.generate_batch_embeddings([])) == []
    assert rec.requests == []


def test_a_vector_of_the_wrong_dimension_is_refused(recorder):
    recorder(default={"model": "nomic-embed-text:latest", "embeddings": [[0.1] * 1536]})
    provider = OllamaEmbeddingProvider(dimensions=768)

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_embedding("one"))

    assert caught.value.details == {"expected": 768, "received": 1536}


def test_the_wrong_number_of_vectors_is_refused(recorder):
    recorder(default={"model": "nomic-embed-text:latest", "embeddings": [[0.1] * 768]})
    provider = OllamaEmbeddingProvider(dimensions=768)

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_batch_embeddings(["one", "two"]))

    assert caught.value.details == {"expected": 2, "received": 1}


def test_a_missing_embedding_model_names_the_pull_command(recorder):
    recorder(responses=[httpx.Response(404, json={"error": "model 'nomic-embed-text' not found"})])
    provider = OllamaEmbeddingProvider(model="nomic-embed-text:latest")

    with pytest.raises(ProviderError) as caught:
        run(provider.generate_embedding("one"))

    assert "ollama pull nomic-embed-text:latest" in str(caught.value)


# --------------------------------------------------------------------------- #
# The 768-dimensional vectors fit the schema
# --------------------------------------------------------------------------- #


def test_a_768_dimensional_embedding_round_trips_through_pgvector(db_session, user_with_token):
    """The column is vector(768) after migration 0003; a real vector must fit."""
    from app.models.memory import Memory
    from app.services import memory_service

    user, _headers = user_with_token("Vectors")
    memory = memory_service.create_memory(
        db_session,
        user_id=user.id,
        content="Lives in Bengaluru",
        memory_type="personal_fact",
    )
    vector = [0.01 * (index % 7) for index in range(768)]
    memory.embedding = vector
    db_session.commit()
    db_session.expire_all()

    stored = db_session.get(Memory, memory.id)

    assert stored.embedding is not None
    assert len(stored.embedding) == 768

    results = memory_service.retrieve(
        db_session,
        user_id=user.id,
        query_text="where does the user live",
        query_embedding=vector,
        record_access=False,
    )
    assert [candidate.id for candidate in results] == [str(memory.id)]


def test_a_vector_of_the_old_dimension_is_rejected(db_session, user_with_token):
    """1536 dimensions no longer fit; the failure is loud, not silently truncated."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.services import memory_service

    user, _headers = user_with_token("OldVector")
    memory = memory_service.create_memory(
        db_session, user_id=user.id, content="Old dimensions", memory_type="personal_fact"
    )
    memory.embedding = [0.1] * 1536

    with pytest.raises(SQLAlchemyError):
        db_session.commit()
    db_session.rollback()

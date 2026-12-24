"""The provider must not leave an HTTP client open behind each call.

Every call builds its own client because each request runs on its own event
loop, so the client has to be closed when the call ends — including when the
call fails, and including when a stream is abandoned early. These tests use a
fake client that records whether it was entered and exited.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.core.errors import ProviderError
from app.providers.base import ChatMessage
from app.providers.openai_provider import OpenAIEmbeddingProvider, OpenAIProvider

MESSAGES = [ChatMessage(role="user", content="what do you remember about me?")]


def completion(text: str = "grounded answer") -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason="stop")],
        model="fake-model",
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=2, total_tokens=3),
    )


class FakeClient:
    """Stands in for AsyncOpenAI and records its own lifecycle."""

    def __init__(self, *, fail: bool = False, stream_chunks: list[str] | None = None) -> None:
        self.entered = 0
        self.exited = 0
        self.fail = fail
        self.stream_chunks = stream_chunks or ["Hel", "lo"]
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self.embeddings = SimpleNamespace(create=self._embed)

    async def __aenter__(self) -> "FakeClient":
        self.entered += 1
        return self

    async def __aexit__(self, *_exc_info) -> None:
        self.exited += 1

    async def _create(self, **kwargs):
        if self.fail:
            raise ValueError("provider exploded")
        if kwargs.get("stream"):
            return self._stream()
        if kwargs.get("response_format"):
            return completion(json.dumps({"memories": []}))
        return completion()

    async def _stream(self):
        for chunk in self.stream_chunks:
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=chunk))])

    async def _embed(self, **_kwargs):
        return SimpleNamespace(data=[SimpleNamespace(embedding=[0.1] * 1536)])


def provider_with(client: FakeClient, **kwargs) -> OpenAIProvider:
    provider = OpenAIProvider(api_key="sk-test", **kwargs)
    provider._client = lambda: client  # type: ignore[method-assign]
    return provider


def embedding_provider_with(client: FakeClient) -> OpenAIEmbeddingProvider:
    # OpenAI's model returns 1536 dimensions; the fake client answers with that.
    provider = OpenAIEmbeddingProvider(api_key="sk-test", dimensions=1536)
    provider._client = lambda: client  # type: ignore[method-assign]
    return provider


def test_a_completion_closes_its_client():
    client = FakeClient()
    result = asyncio.run(provider_with(client).generate_response(MESSAGES))

    assert result.text == "grounded answer"
    assert (client.entered, client.exited) == (1, 1)


def test_structured_output_closes_its_client():
    client = FakeClient()
    asyncio.run(provider_with(client).generate_structured_output(MESSAGES, {"type": "object"}))

    assert (client.entered, client.exited) == (1, 1)


def test_embeddings_close_their_client():
    client = FakeClient()
    vectors = asyncio.run(embedding_provider_with(client).generate_batch_embeddings(["hello"]))

    assert len(vectors) == 1
    assert (client.entered, client.exited) == (1, 1)


def test_a_failing_call_still_closes_its_client():
    client = FakeClient(fail=True)
    provider = provider_with(client)

    with pytest.raises(ProviderError):
        asyncio.run(provider.generate_response(MESSAGES))

    assert (client.entered, client.exited) == (1, 1)


def test_a_consumed_stream_closes_its_client():
    client = FakeClient(stream_chunks=["Hel", "lo"])

    async def consume() -> list[str]:
        return [chunk async for chunk in provider_with(client).stream_response(MESSAGES)]

    assert asyncio.run(consume()) == ["Hel", "lo"]
    assert (client.entered, client.exited) == (1, 1)


def test_an_abandoned_stream_closes_its_client():
    """The user navigates away mid-answer: the generator is closed, so must the client."""
    client = FakeClient(stream_chunks=["a", "b", "c"])
    provider = provider_with(client)

    async def abandon() -> str:
        stream = provider.stream_response(MESSAGES)
        first = await stream.__anext__()
        await stream.aclose()
        return first

    assert asyncio.run(abandon()) == "a"
    assert (client.entered, client.exited) == (1, 1)


def test_each_call_gets_its_own_client():
    clients: list[FakeClient] = []

    def factory():
        client = FakeClient()
        clients.append(client)
        return client

    provider = OpenAIProvider(api_key="sk-test")
    provider._client = factory  # type: ignore[method-assign]

    asyncio.run(provider.generate_response(MESSAGES))
    asyncio.run(provider.generate_response(MESSAGES))

    assert len(clients) == 2
    assert all(client.exited == 1 for client in clients)

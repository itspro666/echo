"""The provider path must work from both call contexts we actually use.

Routes run in the threadpool (no event loop of their own), the streaming route
runs inside the server loop, and Celery tasks run in a worker process. Calling
`run_until_complete` in any of them used to raise RuntimeError, which is what
these tests pin down.
"""

import asyncio
import threading

import pytest

from app.core.errors import ProviderError
from app.providers.base import ChatMessage, CompletionResult, TokenUsage
from app.providers.openai_provider import OpenAIProvider
from app.services import chat_service

MESSAGES = [ChatMessage(role="user", content="hello")]


class FakeProvider:
    name = "fake"

    async def generate_response(self, messages, *, model=None, temperature=0.7):
        await asyncio.sleep(0)
        return CompletionResult(
            text="grounded answer", model="fake-model", usage=TokenUsage(3, 5, 8)
        )


@pytest.fixture
def fake_provider(monkeypatch):
    monkeypatch.setattr(chat_service, "get_ai_provider", lambda: FakeProvider())


def test_generate_reply_from_worker_thread(fake_provider):
    """This is how a sync FastAPI route calls the provider."""
    result: dict = {}

    def call() -> None:
        try:
            result["value"] = chat_service.generate_reply(MESSAGES)
        except Exception as exc:  # pragma: no cover - failure path
            result["error"] = exc

    thread = threading.Thread(target=call)
    thread.start()
    thread.join()

    assert "error" not in result, result.get("error")
    text, usage = result["value"]
    assert text == "grounded answer"
    assert usage == {"prompt_tokens": 3, "completion_tokens": 5, "model": "fake-model"}


def test_generate_reply_from_event_loop(fake_provider):
    """This is how an async caller must reach the provider."""
    text, usage = asyncio.run(chat_service.generate_reply_async(MESSAGES))
    assert text == "grounded answer"
    assert usage["model"] == "fake-model"


def test_embed_text_returns_none_without_key(monkeypatch):
    monkeypatch.setattr(chat_service.settings, "openai_api_key", "")
    assert asyncio.run(chat_service.embed_text("anything")) is None


class FakeRateLimitError(Exception):
    """Mirrors the SDK: the class name does not contain `rate_limit`."""

    status_code = 429


class FakeServerError(Exception):
    status_code = 503


class FakeAuthError(Exception):
    status_code = 401


@pytest.mark.parametrize(
    "exc,expected",
    [
        (FakeRateLimitError(), True),
        (FakeServerError(), True),
        (TimeoutError(), True),
        (FakeAuthError(), False),
        (ValueError("bad input"), False),
    ],
)
def test_retryable_classification(exc, expected):
    assert OpenAIProvider._is_retryable(exc) is expected


def test_rate_limit_is_retried_then_succeeds(monkeypatch):
    """A 429 must be retried instead of surfacing as a provider failure."""

    class FlakyClient:
        def __init__(self):
            self.calls = 0
            self.chat = self
            self.completions = self

        async def create(self, **kwargs):
            self.calls += 1
            if self.calls < 3:
                raise FakeRateLimitError("slow down")
            return _Completion()

    client = FlakyClient()
    provider = OpenAIProvider(api_key="test-key")
    monkeypatch.setattr(provider, "_client", lambda: client)
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)

    result = asyncio.run(provider.generate_response(MESSAGES))

    assert result.text == "after retry"
    assert client.calls == 3


def test_auth_error_is_not_retried(monkeypatch):
    class DeniedClient:
        def __init__(self):
            self.calls = 0
            self.chat = self
            self.completions = self

        async def create(self, **kwargs):
            self.calls += 1
            raise FakeAuthError("bad key")

    client = DeniedClient()
    provider = OpenAIProvider(api_key="test-key")
    monkeypatch.setattr(provider, "_client", lambda: client)

    with pytest.raises(ProviderError):
        asyncio.run(provider.generate_response(MESSAGES))
    assert client.calls == 1


async def _no_sleep(_seconds):
    return None


def _Completion():
    class Choice:
        message = type("M", (), {"content": "after retry"})()
        finish_reason = "stop"

    class Response:
        choices = [Choice()]
        model = "fake-model"
        usage = TokenUsage(1, 2, 3)

    return Response()

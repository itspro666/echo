"""The chat completion must run in the context the route actually provides.

`POST /api/v1/chat` is a sync endpoint, so Starlette runs it in a worker thread
via `anyio.to_thread`, where there is no current event loop. Calling a provider
through `asyncio.get_event_loop()` in that thread raises `RuntimeError`, which
surfaces to the client as a 500 on every request.
"""

import asyncio
import threading
import uuid

import anyio
import pytest

from app.providers.base import ChatMessage, CompletionResult, TokenUsage
from app.services import chat_service

MESSAGES = [ChatMessage(role="user", content="what do you remember about me?")]


class FakeProvider:
    """Stands in for the OpenAI provider without touching the network."""

    name = "fake"

    def __init__(self) -> None:
        self.calls = 0

    async def generate_response(self, messages, *, model=None, temperature=0.7):
        self.calls += 1
        await asyncio.sleep(0)
        return CompletionResult(
            text="grounded answer",
            model="fake-model",
            usage=TokenUsage(prompt_tokens=3, completion_tokens=5, total_tokens=8),
        )


@pytest.fixture
def fake_provider(monkeypatch):
    provider = FakeProvider()
    monkeypatch.setattr(chat_service, "get_ai_provider", lambda: provider)
    return provider


def test_generate_reply_works_in_the_route_threadpool(fake_provider):
    """This is exactly how Starlette invokes a sync endpoint."""
    text, usage = asyncio.run(anyio.to_thread.run_sync(chat_service.generate_reply, MESSAGES))

    assert text == "grounded answer"
    assert usage == {"prompt_tokens": 3, "completion_tokens": 5, "model": "fake-model"}
    assert fake_provider.calls == 1


def test_generate_reply_works_in_a_plain_worker_thread(fake_provider):
    """A bare thread has no event loop either; the fix must not depend on anyio."""
    result: dict = {}

    def call() -> None:
        try:
            result["value"] = chat_service.generate_reply(MESSAGES)
        except Exception as exc:  # pragma: no cover - failure path
            result["error"] = exc

    thread = threading.Thread(target=call)
    thread.start()
    thread.join()

    assert "error" not in result, repr(result.get("error"))
    assert result["value"][0] == "grounded answer"


def test_generate_reply_still_works_from_the_main_thread(fake_provider):
    text, _usage = chat_service.generate_reply(MESSAGES)
    assert text == "grounded answer"


def test_chat_endpoint_returns_a_reply_from_the_route_threadpool(monkeypatch, fake_provider):
    """End-to-end through Starlette: this is the 500 the endpoint was returning.

    The database-facing orchestration is stubbed so the test needs no database;
    the provider call, the threadpool dispatch and the response model are real.
    """
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from app.api.deps import get_current_user, get_session
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid.uuid4())
    app.dependency_overrides[get_session] = lambda: MagicMock()

    conversation = SimpleNamespace(id=uuid.uuid4())
    user_row = SimpleNamespace(id=uuid.uuid4(), content="what do you remember about me?")
    assistant_row = SimpleNamespace(id=uuid.uuid4())

    monkeypatch.setattr(
        chat_service, "get_or_create_conversation", lambda *args, **kwargs: conversation
    )
    monkeypatch.setattr(
        chat_service, "prepare_turn", lambda *args, **kwargs: (user_row, [], MESSAGES)
    )
    monkeypatch.setattr(chat_service, "complete_turn", lambda *args, **kwargs: assistant_row)

    response = TestClient(app).post("/api/v1/chat", json={"message": "what do you remember?"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reply"] == "grounded answer"
    assert body["message_id"] == str(assistant_row.id)
    assert body["conversation_id"] == str(conversation.id)

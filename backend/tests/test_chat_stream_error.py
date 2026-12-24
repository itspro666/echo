"""A failed chat stream must not hand its exception text to the browser.

`event_stream` used to emit `str(exc)` in its error frame, so whatever the
provider or database said — a key fragment, an upstream URL, the user's own
words — was delivered to the client. The frame now carries a fixed sentence and
the diagnostic goes to the log as a class name and frame list.
"""

import json
import logging
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user, get_session
from app.api.v1.routes.chat import GENERIC_STREAM_ERROR
from app.main import create_app
from app.models.account import User

SECRET = "sk-live-SECRET0123456789"
UPSTREAM = "https://internal.provider/v1/chat"
USER_WORDS = "my divorce paperwork"


class ExplodingProvider:
    name = "exploding"

    def __init__(self, error: Exception) -> None:
        self.error = error

    async def stream_response(self, messages):  # noqa: ANN001, ANN201 - test double
        raise self.error
        yield ""  # pragma: no cover - makes this an async generator


@pytest.fixture
def make_user(db_session):
    def _make() -> User:
        user = User(
            name="Stream User",
            email=f"stream-{uuid.uuid4().hex[:12]}@example.com",
            password_hash="scrypt$placeholder",
        )
        db_session.add(user)
        db_session.commit()
        return user

    return _make


def stream_with(db_session, user, error: Exception, monkeypatch) -> list[dict]:
    # The route calls the registry directly rather than through Depends, so the
    # provider is swapped on the module that uses it.
    monkeypatch.setattr("app.api.v1.routes.chat.get_ai_provider", lambda: ExplodingProvider(error))
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=user.id)
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        client = TestClient(app)
        response = client.post(
            "/api/v1/chat/stream",
            json={"message": f"please remember {USER_WORDS}", "conversation_id": None},
        )
        assert response.status_code == 200
        frames = [
            json.loads(line[len("data: ") :])
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        return frames
    finally:
        app.dependency_overrides.clear()


def test_the_error_frame_carries_a_fixed_sentence(db_session, make_user, monkeypatch):
    user = make_user()
    error = RuntimeError(f"provider rejected key {SECRET} at {UPSTREAM}")

    frames = stream_with(db_session, user, error, monkeypatch)

    error_frames = [frame for frame in frames if frame["type"] == "error"]
    assert len(error_frames) == 1
    assert error_frames[0]["message"] == GENERIC_STREAM_ERROR
    # The stream still terminates the way the client expects.
    assert frames[-1]["type"] == "done"
    assert [frame["type"] for frame in frames][0] == "start"


def test_no_exception_text_reaches_the_client(db_session, make_user, monkeypatch):
    user = make_user()
    error = RuntimeError(f"provider rejected key {SECRET} at {UPSTREAM}")

    frames = stream_with(db_session, user, error, monkeypatch)

    body = json.dumps(frames)
    assert SECRET not in body
    assert UPSTREAM not in body
    assert "provider rejected" not in body
    assert USER_WORDS not in body


def test_a_database_error_is_handled_the_same_way(db_session, make_user, monkeypatch):
    user = make_user()
    error = ValueError('psycopg.errors.UndefinedTable: relation "memory" does not exist')

    frames = stream_with(db_session, user, error, monkeypatch)

    body = json.dumps(frames)
    assert [frame["message"] for frame in frames if frame["type"] == "error"] == [
        GENERIC_STREAM_ERROR
    ]
    assert "psycopg" not in body
    assert "UndefinedTable" not in body


def test_the_log_locates_the_failure_without_its_message(
    db_session, make_user, monkeypatch, caplog
):
    user = make_user()
    error = RuntimeError(f"provider rejected key {SECRET} at {UPSTREAM}")

    with caplog.at_level(logging.ERROR, logger="app.api.v1.routes.chat"):
        stream_with(db_session, user, error, monkeypatch)

    records = [record for record in caplog.records if record.getMessage() == "chat stream failed"]
    assert len(records) == 1
    fields = records[0].extra_fields  # type: ignore[attr-defined]
    assert fields["error_type"] == "RuntimeError"
    assert fields["frames"], "the traceback frames are what makes the log useful"
    assert any("stream_response" in frame for frame in fields["frames"])
    # Nothing the exception carried is written to the log.
    logged = json.dumps(fields)
    assert SECRET not in logged
    assert UPSTREAM not in logged
    assert "provider rejected" not in logged
    assert USER_WORDS not in logged

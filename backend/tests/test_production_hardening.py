"""Production defaults: no docs, no debug, and a configuration that must be explicit.

These build real applications from real settings and make real HTTP requests, so
they fail if the wiring is removed rather than if a boolean changes.
"""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app

STRONG_SECRET = "a-production-secret-that-is-not-the-default"


def production_settings(**overrides) -> Settings:
    return Settings(env="production", secret_key=STRONG_SECRET, **overrides)


@pytest.fixture
def production_app(monkeypatch):
    monkeypatch.setattr("app.main.settings", production_settings())
    return create_app()


@pytest.fixture
def development_app(monkeypatch):
    monkeypatch.setattr("app.main.settings", Settings(env="development", debug=True))
    return create_app()


# --------------------------------------------------------------------------- #
# Configuration defaults and validation
# --------------------------------------------------------------------------- #


def test_debug_defaults_to_false(monkeypatch):
    monkeypatch.delenv("ECHO_DEBUG", raising=False)

    assert Settings().debug is False


def test_production_is_recognised_however_it_is_spelled(monkeypatch):
    monkeypatch.delenv("ECHO_ENV", raising=False)

    for spelling in ("production", "PRODUCTION", " Production ", "prod"):
        settings = Settings(env=spelling, secret_key=STRONG_SECRET)
        assert settings.env == "production"
        assert settings.is_production is True


def test_development_and_test_environments_are_recognised(monkeypatch):
    monkeypatch.delenv("ECHO_ENV", raising=False)

    assert Settings(env="dev").env == "development"
    assert Settings(env="test").env == "test"
    assert Settings(env="test").is_production is False
    assert Settings().env == "development"


def test_an_unknown_environment_is_rejected(monkeypatch):
    monkeypatch.delenv("ECHO_ENV", raising=False)

    with pytest.raises(ValidationError, match="ECHO_ENV must be one of"):
        Settings(env="staging")


def test_production_refuses_debug_mode(monkeypatch):
    monkeypatch.delenv("ECHO_ENV", raising=False)

    with pytest.raises(ValidationError, match="ECHO_DEBUG must be false in production"):
        Settings(env="production", debug=True, secret_key=STRONG_SECRET)


def test_production_refuses_debug_set_through_the_environment(monkeypatch):
    monkeypatch.setenv("ECHO_DEBUG", "true")

    with pytest.raises(ValidationError, match="ECHO_DEBUG must be false in production"):
        Settings(env="production", secret_key=STRONG_SECRET)


def test_development_may_enable_debug(monkeypatch):
    monkeypatch.delenv("ECHO_ENV", raising=False)

    assert Settings(env="development", debug=True).debug is True


def test_production_still_refuses_the_default_secret(monkeypatch):
    monkeypatch.delenv("ECHO_ENV", raising=False)

    with pytest.raises(ValidationError, match="ECHO_SECRET_KEY must be set in production"):
        Settings(env="production", debug=False, secret_key="dev-only-change-me")


def test_a_failed_validation_does_not_print_the_settings(monkeypatch):
    """Pydantic echoes the failing field only, never the whole configuration."""
    monkeypatch.setenv("ECHO_OPENAI_API_KEY", "sk-should-never-be-printed")
    monkeypatch.setenv("ECHO_DATABASE_URL", "postgresql+psycopg://user:hunter2@db/echo")

    with pytest.raises(ValidationError) as excinfo:
        Settings(env="production", debug=True, secret_key=STRONG_SECRET)

    message = str(excinfo.value)
    assert "sk-should-never-be-printed" not in message
    assert "hunter2" not in message
    assert STRONG_SECRET not in message


# --------------------------------------------------------------------------- #
# Documentation routes
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_production_serves_no_documentation(production_app, path):
    response = TestClient(production_app).get(path)

    assert response.status_code == 404
    assert "swagger" not in response.text.lower()
    assert "openapi" not in response.text.lower()


def test_production_still_serves_the_api(production_app):
    client = TestClient(production_app)

    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"


def test_production_still_requires_authentication(production_app):
    response = TestClient(production_app).get("/api/v1/memories")

    assert response.status_code == 401


def test_production_schema_is_not_reachable_through_another_route(production_app):
    client = TestClient(production_app)

    for path in ("/openapi.json", "/api/v1/openapi.json", "/docs/oauth2-redirect"):
        assert client.get(path).status_code == 404


def test_development_keeps_its_documentation(development_app):
    client = TestClient(development_app)

    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "swagger" in docs.text.lower()

    redoc = client.get("/redoc")
    assert redoc.status_code == 200

    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    assert "/api/v1/memories" in schema.json()["paths"]


def test_the_test_environment_keeps_its_documentation(monkeypatch):
    monkeypatch.setattr("app.main.settings", Settings(env="test"))
    client = TestClient(create_app())

    assert client.get("/openapi.json").status_code == 200


# --------------------------------------------------------------------------- #
# Error responses
# --------------------------------------------------------------------------- #


def test_an_unhandled_error_reveals_nothing_in_production(production_app):
    @production_app.get("/api/v1/boom")
    def boom():
        raise RuntimeError("connection to postgres://user:hunter2@db failed")

    response = TestClient(production_app, raise_server_exceptions=False).get("/api/v1/boom")

    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": "something went wrong"}
    }
    assert "hunter2" not in response.text
    assert "Traceback" not in response.text
    assert "RuntimeError" not in response.text


def test_validation_errors_stay_sanitised_in_production(production_app):
    response = TestClient(production_app).post(
        "/api/v1/auth/register", json={"email": "not-an-email"}
    )

    assert response.status_code == 422
    assert "password_hash" not in response.text
    assert "Traceback" not in response.text

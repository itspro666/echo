"""`.env.example` documents every setting, and the settings it documents work.

D5 was that two settings — `ECHO_API_PREFIX` and `ECHO_DB_ECHO` — existed in the
configuration model but appeared in no example or document, so nobody could find
them. The first test here fails the moment a setting is added without being
documented; the rest prove the two behave as the example claims.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, settings
from app.db import session as db_session

ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"
DOCUMENTED = dict(
    line.split("=", 1)
    for line in ENV_EXAMPLE.read_text().splitlines()
    if line.strip() and not line.strip().startswith("#") and "=" in line
)


def test_every_setting_is_documented_in_the_example():
    missing = [
        f"ECHO_{name.upper()}"
        for name in Settings.model_fields
        if f"ECHO_{name.upper()}" not in DOCUMENTED
    ]

    assert missing == []


def test_the_example_has_no_setting_the_model_does_not_know():
    known = {f"ECHO_{name.upper()}" for name in Settings.model_fields}
    documented_backend = {key for key in DOCUMENTED if key.startswith("ECHO_")}

    assert documented_backend <= known


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("ECHO_API_PREFIX", "/api/v1"),
        ("ECHO_DB_ECHO", "false"),
        ("ECHO_EXPORT_STORAGE_DIR", "var/exports"),
        ("ECHO_EXPORT_EXPIRY_DAYS", "7"),
    ],
)
def test_the_documented_value_is_the_default(key, expected):
    assert DOCUMENTED[key] == expected
    field = key.removeprefix("ECHO_").lower()
    # Compare through the model so `false` and `False` are the same answer.
    assert Settings(**{field: DOCUMENTED[key]}).__getattribute__(field) == getattr(
        Settings(), field
    )


def test_a_documented_value_parses_into_the_model():
    assert Settings(api_prefix="/api/v2").api_prefix == "/api/v2"
    assert Settings(db_echo="true").db_echo is True
    assert Settings(db_echo="false").db_echo is False
    assert Settings(export_expiry_days="14").export_expiry_days == 14


def test_the_api_prefix_moves_every_route(monkeypatch):
    from app.main import create_app

    monkeypatch.setattr(settings, "api_prefix", "/api/v9")
    client = TestClient(create_app())

    assert client.get("/api/v9/health").status_code == 200
    assert client.get("/api/v1/health").status_code == 404


def test_db_echo_switches_statement_logging(monkeypatch):
    monkeypatch.setattr(settings, "db_echo", True)
    db_session.get_engine.cache_clear()
    try:
        assert db_session.get_engine().echo is True

        monkeypatch.setattr(settings, "db_echo", False)
        db_session.get_engine.cache_clear()
        assert db_session.get_engine().echo is False
    finally:
        db_session.get_engine.cache_clear()

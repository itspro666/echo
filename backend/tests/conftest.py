"""Test configuration: environment first, then imports."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("ECHO_ENV", "test")
os.environ.setdefault("ECHO_SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("ECHO_DATABASE_URL", "postgresql+psycopg://echo:echo@localhost:5432/echo")
os.environ.setdefault("ECHO_OPENAI_API_KEY", "")


# --------------------------------------------------------------------------- #
# Database-backed integration tests
#
# These run against a real PostgreSQL with pgvector, because the behaviour they
# cover (row locks, JSONB, vector distance, FK cascades, cross-user isolation)
# only exists in the database. Without a reachable database they are skipped, so
# a laptop without Postgres still gets a green unit suite; CI sets
# ECHO_TEST_REQUIRE_DATABASE=1 so a missing database fails loudly instead of
# quietly turning the suite into a no-op.
# --------------------------------------------------------------------------- #

import pytest  # noqa: E402 - deliberately after the environment is set
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402


@pytest.fixture(scope="session")
def database_engine():
    from app.core.config import settings

    try:
        engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
        with engine.connect() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            connection.commit()
    except Exception as exc:  # noqa: BLE001 - any connection failure means "no database"
        if os.environ.get("ECHO_TEST_REQUIRE_DATABASE") == "1":
            pytest.fail(f"integration database is required but unavailable: {exc}")
        pytest.skip(f"no PostgreSQL available for integration tests: {exc}")

    import app.models  # noqa: F401 - registers every table on the metadata
    from app.db.base import Base

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(database_engine):
    """A session whose writes are rolled back, so tests cannot leak state.

    Service functions call `commit()`; binding the session to an outer
    transaction with savepoint joins keeps those commits local to the test.
    """
    connection = database_engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def statements(database_engine):
    """Every statement the engine sends, in order, for query-count assertions."""
    from sqlalchemy import event

    seen: list[str] = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        seen.append(" ".join(statement.split()))

    event.listen(database_engine, "before_cursor_execute", before_cursor_execute)
    try:
        yield seen
    finally:
        event.remove(database_engine, "before_cursor_execute", before_cursor_execute)

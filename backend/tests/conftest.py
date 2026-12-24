"""Test configuration: environment first, then imports."""

import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("ECHO_ENV", "test")
os.environ.setdefault("ECHO_SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("ECHO_DATABASE_URL", "postgresql+psycopg://echo:echo@localhost:5432/echo")
os.environ.setdefault("ECHO_OPENAI_API_KEY", "")


# --------------------------------------------------------------------------- #
# Database-backed integration tests
#
# The schema under test is built by `alembic upgrade head`, never by
# `Base.metadata.create_all`: a suite that creates its own tables from the models
# cannot notice that the migration chain is broken or that a revision was
# forgotten, because it never runs it.
#
# Each run uses its own database, named after the configured one with a `_test`
# suffix, so a developer's working database is never migrated or dropped. The
# database is created, migrated, used and dropped by this fixture.
#
# Migrations need the `vector` and `pg_trgm` extensions. Without them they fail,
# and these tests are skipped — unless CI sets ECHO_TEST_REQUIRE_DATABASE=1, where
# a missing extension must be a failure rather than a silent no-op.
# --------------------------------------------------------------------------- #

import subprocess  # noqa: E402 - deliberately after the environment is set

import pytest  # noqa: E402 - deliberately after the environment is set
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]
REQUIRED_EXTENSIONS = ("vector", "pg_trgm")


def _require_database() -> bool:
    return os.environ.get("ECHO_TEST_REQUIRE_DATABASE") == "1"


def _test_database_url(base_url: str) -> str:
    """The configured database's name plus `_test`, on the same server."""
    url = make_url(base_url)
    if not url.database:
        raise RuntimeError("ECHO_DATABASE_URL must name a database")
    return url.set(database=f"{url.database}_test").render_as_string(hide_password=False)


def _unavailable(reason: str) -> None:
    """Fail in CI, skip on a laptop — the same rule the suite always had."""
    if _require_database():
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture(scope="session")
def database_engine():
    """A throwaway database built by the Alembic chain, dropped afterwards."""
    from app.core.config import settings

    try:
        url = _test_database_url(settings.database_url)
        name = make_url(url).database
        admin = create_engine(settings.database_url, isolation_level="AUTOCOMMIT", future=True)
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        admin.dispose()
    except Exception as exc:  # noqa: BLE001 - any failure here means "no test database"
        _unavailable(f"no PostgreSQL test database available: {type(exc).__name__}")
        return

    migration = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env={**os.environ, "ECHO_DATABASE_URL": url},
        capture_output=True,
        text=True,
        check=False,
    )
    if migration.returncode != 0:
        missing = [name for name in REQUIRED_EXTENSIONS if name in migration.stderr]
        detail = (
            f"missing PostgreSQL extension(s): {', '.join(missing)}"
            if missing
            else "alembic upgrade head failed"
        )
        _unavailable(
            f"{detail} — the test schema is built by the migrations, so these tests "
            f"cannot run here (CI uses pgvector/pgvector:pg16)"
        )
        return

    engine = create_engine(url, pool_pre_ping=True, future=True)
    yield engine
    engine.dispose()
    admin = create_engine(settings.database_url, isolation_level="AUTOCOMMIT", future=True)
    try:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        admin.dispose()


@pytest.fixture
def user_with_token(db_session):
    """Create a user and a real access token for them."""
    from app.models.account import User
    from app.services import auth_service

    def _make(label: str = "User") -> tuple[User, dict[str, str]]:
        user = User(
            name=f"{label} User",
            email=f"{label.lower()}-{uuid.uuid4().hex[:12]}@example.com",
            password_hash="scrypt$placeholder",
        )
        db_session.add(user)
        db_session.commit()
        pair = auth_service.issue_tokens(db_session, user)
        return user, {"Authorization": f"Bearer {pair['access_token']}"}

    return _make


@pytest.fixture
def api_client(db_session):
    """The real application, with only the database session swapped for the test's.

    Authentication is the real dependency: pass the headers from
    `user_with_token` and the request is resolved from the bearer token.
    """
    from fastapi.testclient import TestClient

    from app.api.deps import get_session
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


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

"""The database under test must come from the Alembic chain, not from the models.

The history checks need no database. The schema checks run against the database
`tests/conftest.py` builds by applying every migration, so they fail if a
revision is missing, if an index or constraint the migration creates disappears,
or if the migrated schema drifts from the ORM.
"""

from pathlib import Path

from sqlalchemy import text

import app.models  # noqa: F401 - registers every model on the metadata
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from app.db.base import Base

BACKEND_DIR = Path(__file__).resolve().parents[1]

# The only indexes that exist in the database and not on the ORM metadata: they
# are PostgreSQL-specific and the migration issues them as raw SQL.
DATABASE_ONLY_INDEXES = {
    "ix_memories_embedding_hnsw",
    "ix_memories_content_fts",
    "ix_messages_content_trgm",
}


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def script_directory() -> ScriptDirectory:
    return ScriptDirectory.from_config(alembic_config())


# --------------------------------------------------------------------------- #
# Migration history — no database needed
# --------------------------------------------------------------------------- #


def test_the_migration_scripts_are_discoverable():
    revisions = list(script_directory().walk_revisions())

    assert len(revisions) >= 1


def test_the_history_has_exactly_one_head():
    assert len(script_directory().get_heads()) == 1


def test_the_head_is_the_expected_revision():
    assert script_directory().get_current_head() == "0002"


def test_every_revision_resolves_back_to_the_initial_one():
    revisions = list(script_directory().walk_revisions())

    assert revisions[-1].down_revision is None
    assert all(revision.revision for revision in revisions)


def test_no_revision_depends_on_an_unknown_revision():
    revisions = {revision.revision for revision in script_directory().walk_revisions()}

    for revision in script_directory().walk_revisions():
        if revision.down_revision is not None:
            assert revision.down_revision in revisions


# --------------------------------------------------------------------------- #
# The schema the migrations produce
# --------------------------------------------------------------------------- #


def test_the_database_is_at_the_head_revision(database_engine):
    with database_engine.connect() as connection:
        recorded = (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        )

    assert recorded == [script_directory().get_current_head()]


def test_the_required_extensions_exist(database_engine):
    with database_engine.connect() as connection:
        installed = set(
            connection.execute(text("SELECT extname FROM pg_extension")).scalars().all()
        )

    assert {"vector", "pg_trgm"} <= installed


def test_the_migrated_tables_are_exactly_the_modelled_tables(database_engine):
    with database_engine.connect() as connection:
        migrated = set(
            connection.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name <> 'alembic_version'"
                )
            )
            .scalars()
            .all()
        )

    assert migrated == set(Base.metadata.tables)


def test_the_indexes_that_only_the_migration_creates_are_present(database_engine):
    """`create_all` cannot make these; only the migration's raw SQL does."""
    with database_engine.connect() as connection:
        migrated = set(
            connection.execute(text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"))
            .scalars()
            .all()
        )

    assert DATABASE_ONLY_INDEXES <= migrated


def test_foreign_keys_keep_the_delete_behaviour_the_lifecycle_relies_on(database_engine):
    """D2's purge and D4's retention both depend on these two rules."""
    with database_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT conrelid::regclass::text AS table_name, confdeltype "
                "FROM pg_constraint "
                "WHERE contype = 'f' AND conrelid::regclass::text IN "
                "('audit_events', 'background_jobs', 'memory_versions')"
            )
        ).all()

    behaviour = set(rows)
    assert ("audit_events", "n") in behaviour  # ON DELETE SET NULL
    assert ("background_jobs", "c") in behaviour  # ON DELETE CASCADE
    assert ("memory_versions", "c") in behaviour


def test_the_migrated_schema_matches_the_models(database_engine):
    """Drift between the chain and the ORM fails here, not in production."""
    with database_engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": True}
        )
        differences = compare_metadata(context, Base.metadata)

    unexpected = []
    for difference in differences:
        kind, payload = difference[0], difference[1]
        name = getattr(payload, "name", None)
        if kind == "remove_index" and name in DATABASE_ONLY_INDEXES:
            continue
        unexpected.append(difference)

    assert unexpected == []


def test_the_migrated_schema_supports_the_application_queries(database_engine, db_session):
    """A round trip through the tables the recent work depends on."""
    import uuid
    from datetime import UTC, datetime

    from app.models.account import User
    from app.models.system import DataExportRequest
    from app.services import account_service, audit_service, memory_service

    user = User(
        name="Migration Smoke",
        email=f"migration-{uuid.uuid4().hex[:10]}@example.com",
        password_hash="scrypt$placeholder",
    )
    db_session.add(user)
    db_session.commit()
    user_id = user.id

    memory = memory_service.create_memory(
        db_session, user_id=user_id, content="Lives in Bengaluru", memory_type="personal_fact"
    )
    memory_service.update_memory(
        db_session, user_id=user_id, memory_id=memory.id, changes={"content": "Lives in Pune"}
    )
    versions = memory_service.list_memory_versions(db_session, user_id=user_id, memory_id=memory.id)
    db_session.add(
        DataExportRequest(
            user_id=user_id, status="requested", format="json", requested_at=datetime.now(UTC)
        )
    )
    account_service.request_account_deletion(db_session, user_id=user_id)
    audit_service.record_event(
        db_session,
        action=audit_service.EXPORT_REQUESTED,
        user_id=user_id,
        resource_type="data_export_request",
    )
    db_session.commit()

    def count(sql: str) -> int:
        return int(db_session.execute(text(sql), {"user_id": user_id}).scalar() or 0)

    assert [version.version for version in versions] == [1, 2]
    assert (
        count(
            "SELECT count(*) FROM memory_versions v JOIN memories m ON m.id = v.memory_id "
            "WHERE m.user_id = :user_id"
        )
        == 2
    )
    assert count("SELECT count(*) FROM data_export_requests WHERE user_id = :user_id") == 1
    # One embedding job from the memory, one purge job from the deletion request.
    assert count("SELECT count(*) FROM background_jobs WHERE user_id = :user_id") == 2
    assert (
        count(
            "SELECT count(*) FROM background_jobs "
            "WHERE user_id = :user_id AND job_type = 'account_purge'"
        )
        == 1
    )
    assert count("SELECT count(*) FROM audit_events WHERE user_id = :user_id") == 2
    assert db_session.get(User, user_id).account_status == "pending_deletion"

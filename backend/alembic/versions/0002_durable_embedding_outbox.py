"""Add durable dispatch metadata to background jobs.

Revision ID: 0002
Revises: 0001

The initial-schema migration builds tables from live ORM metadata. This
migration therefore checks for each addition before altering the table: it
supports both databases that applied the original 0001 schema and clean
databases where the updated 0001 metadata already created these columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {column["name"] for column in inspector.get_columns("background_jobs")}

    if "available_at" not in existing_columns:
        op.add_column(
            "background_jobs",
            sa.Column("available_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.execute(
            sa.text(
                "UPDATE background_jobs SET available_at = created_at "
                "WHERE available_at IS NULL"
            )
        )
        op.alter_column("background_jobs", "available_at", nullable=False)

    if "dedupe_key" not in existing_columns:
        op.add_column(
            "background_jobs",
            sa.Column("dedupe_key", sa.String(length=200), nullable=True),
        )

    if "locked_at" not in existing_columns:
        op.add_column(
            "background_jobs",
            sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        )

    if "dispatched_at" not in existing_columns:
        op.add_column(
            "background_jobs",
            sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        )

    inspector = sa.inspect(bind)
    existing_indexes = {index["name"] for index in inspector.get_indexes("background_jobs")}

    if "ix_background_jobs_dispatch" not in existing_indexes:
        op.create_index(
            "ix_background_jobs_dispatch",
            "background_jobs",
            ["job_type", "status", "available_at"],
        )

    if "uq_background_jobs_dedupe_key" not in existing_indexes:
        op.create_index(
            "uq_background_jobs_dedupe_key",
            "background_jobs",
            ["dedupe_key"],
            unique=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_indexes = {index["name"] for index in inspector.get_indexes("background_jobs")}

    if "uq_background_jobs_dedupe_key" in existing_indexes:
        op.drop_index("uq_background_jobs_dedupe_key", table_name="background_jobs")
    if "ix_background_jobs_dispatch" in existing_indexes:
        op.drop_index("ix_background_jobs_dispatch", table_name="background_jobs")

    existing_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("background_jobs")
    }
    for column_name in ("dispatched_at", "locked_at", "dedupe_key", "available_at"):
        if column_name in existing_columns:
            op.drop_column("background_jobs", column_name)

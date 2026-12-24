"""Export archive metadata: where the archive is, how big it is, how it failed.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-24

`data_export_requests` recorded that an export was asked for and nothing about
what happened next. These five columns carry the rest of the lifecycle: the key
of the stored archive (not a path), its size, the exception class of the last
failure (never its message), how many attempts have been made, and when the
current attempt started so an abandoned one can be picked up again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "data_export_requests", sa.Column("storage_key", sa.String(length=255), nullable=True)
    )
    op.add_column(
        "data_export_requests", sa.Column("archive_size_bytes", sa.Integer(), nullable=True)
    )
    op.add_column(
        "data_export_requests", sa.Column("failure_reason", sa.String(length=60), nullable=True)
    )
    op.add_column(
        "data_export_requests",
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "data_export_requests",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("data_export_requests", "started_at")
    op.drop_column("data_export_requests", "attempts")
    op.drop_column("data_export_requests", "failure_reason")
    op.drop_column("data_export_requests", "archive_size_bytes")
    op.drop_column("data_export_requests", "storage_key")

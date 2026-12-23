"""Initial pre-deployment schema: accounts, chat, memory engine, goals, insights, system and durable background-job outbox.

Revision ID: 0001
Revises:
Create Date: 2026-12-22

This is the single clean initial schema for ECHO's first deployment. It is built
from the current ORM metadata, including the durable embedding outbox fields;
there is no deployed database whose earlier schema must be preserved. Later
revisions are generated with `alembic revision --autogenerate` as usual.
"""

from collections.abc import Sequence

from alembic import op

from app.db.base import Base
from app.models import *  # noqa: F401,F403 - registers every table on the metadata

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()

    # pgvector must exist before any vector column is created.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    Base.metadata.create_all(bind=bind)

    # Vector index: HNSW suits cosine distance at this scale; build it after the
    # table exists and keep it user-scoped by filtering user_id in every query.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_memories_embedding_hnsw
        ON memories USING hnsw (embedding vector_cosine_ops)
        WHERE embedding IS NOT NULL
        """
    )

    # Full-text search support for hybrid retrieval.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_memories_content_fts
        ON memories USING gin (to_tsvector('english', content))
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_messages_content_trgm
        ON messages USING gin (content gin_trgm_ops)
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)

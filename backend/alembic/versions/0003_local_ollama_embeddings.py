"""Store 768-dimensional embeddings for the local embedding model.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-25

`memories.embedding` was created as `vector(1536)` for OpenAI's
text-embedding-3-small. The local model ECHO now defaults to,
nomic-embed-text, returns 768-dimensional vectors, and PostgreSQL will not store
one in a 1536-dimensional column.

A 1536-dimensional vector cannot be cast to 768 dimensions and would be
meaningless beside vectors from a different model, so the vectors are cleared —
the memories themselves are untouched — and one `memory_embedding` job is queued
for every memory that had a vector, so the existing outbox rebuilds them with
the configured model. The HNSW index is rebuilt for the new type.

Downgrade restores the column type and the index; the cleared vectors are not
restored, because the original vectors no longer exist anywhere.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HNSW_INDEX = """
    CREATE INDEX IF NOT EXISTS ix_memories_embedding_hnsw
    ON memories USING hnsw (embedding vector_cosine_ops)
    WHERE embedding IS NOT NULL
"""


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_memories_embedding_hnsw")

    # Queue the rebuild before the vectors are cleared: afterwards there is no
    # record of which memories had one. Same shape and dedupe key the service
    # uses, so a memory cannot end up with two embedding jobs.
    op.execute(
        """
        INSERT INTO background_jobs
            (id, user_id, job_type, status, attempts, payload, last_error,
             dedupe_key, created_at, available_at, locked_at, dispatched_at, finished_at)
        SELECT gen_random_uuid(), m.user_id, 'memory_embedding', 'queued', 0,
               jsonb_build_object('memory_id', m.id::text, 'user_id', m.user_id::text),
               NULL, 'memory_embedding:' || m.id::text, now(), now(), NULL, NULL, NULL
        FROM memories m
        WHERE m.embedding IS NOT NULL
          AND m.state IN ('active', 'candidate')
          AND m.deleted_at IS NULL
        ON CONFLICT (dedupe_key) DO NOTHING
        """
    )

    op.execute("UPDATE memories SET embedding = NULL WHERE embedding IS NOT NULL")
    op.execute("ALTER TABLE memories ALTER COLUMN embedding TYPE vector(768)")
    op.execute(HNSW_INDEX)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_memories_embedding_hnsw")
    op.execute("UPDATE memories SET embedding = NULL WHERE embedding IS NOT NULL")
    op.execute("ALTER TABLE memories ALTER COLUMN embedding TYPE vector(1536)")
    op.execute(HNSW_INDEX)

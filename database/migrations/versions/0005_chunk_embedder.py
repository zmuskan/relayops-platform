"""Record which embedder produced each knowledge chunk's vector.

Retrieval refuses to compare a query embedded by one model against vectors stored by
another (same 384 dimensions, different spaces). The table is empty until Phase 4
ingestion, so the NOT NULL column needs no default.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE knowledge_chunks ADD COLUMN embedder text NOT NULL")
    op.execute("CREATE INDEX knowledge_chunks_document_id ON knowledge_chunks (document_id)")
    op.execute("CREATE INDEX knowledge_chunks_embedder ON knowledge_chunks (embedder)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS knowledge_chunks_embedder")
    op.execute("DROP INDEX IF EXISTS knowledge_chunks_document_id")
    op.execute("ALTER TABLE knowledge_chunks DROP COLUMN embedder")

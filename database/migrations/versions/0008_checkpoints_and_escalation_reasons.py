"""LangGraph checkpoint tables, and three escalation reasons the agent's rules need.

The tables are what `langgraph-checkpoint-postgres` 3.3.1 creates in its own `setup()`,
which needs DDL rights that no runtime role has. Differences: indexes are built without
CONCURRENTLY (it cannot run inside Alembic's transaction), and `checkpoint_migrations` is
filled in, so the library sees an up-to-date schema. tests/integration/test_checkpoints.py
compares the result with the library's own.

`relay_app` cannot delete checkpoints: the agent never prunes or deletes a run's history.

Safety-critical (grants): lead engineer only (AGENTS.md §5).

Revision ID: 0008
Revises: 0007
Create Date: 2027-01-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LIBRARY_MIGRATIONS = 10  # versions 0 to 9

OLD_REASONS = (
    "'repeat_contact','high_amount','incomplete_evidence','low_confidence',"
    "'rejected_proposal','expired_proposal','action_refused'"
)
NEW_REASONS = "'transfer_overdue','suspected_fraud','dispute_review'"


def _allow_reasons(reasons: str) -> None:
    op.execute("ALTER TABLE escalations DROP CONSTRAINT escalations_reason_check")
    op.execute(
        f"ALTER TABLE escalations ADD CONSTRAINT escalations_reason_check "
        f"CHECK (reason IN ({reasons}))"
    )


def upgrade() -> None:
    _allow_reasons(f"{OLD_REASONS},{NEW_REASONS}")
    op.execute("CREATE TABLE checkpoint_migrations (v integer PRIMARY KEY)")
    op.execute(
        f"INSERT INTO checkpoint_migrations (v) SELECT generate_series(0, {LIBRARY_MIGRATIONS - 1})"
    )
    op.execute(
        """
        CREATE TABLE checkpoints (
            thread_id            text NOT NULL,
            checkpoint_ns        text NOT NULL DEFAULT '',
            checkpoint_id        text NOT NULL,
            parent_checkpoint_id text,
            type                 text,
            checkpoint           jsonb NOT NULL,
            metadata             jsonb NOT NULL DEFAULT '{}',
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE checkpoint_blobs (
            thread_id     text NOT NULL,
            checkpoint_ns text NOT NULL DEFAULT '',
            channel       text NOT NULL,
            version       text NOT NULL,
            type          text NOT NULL,
            blob          bytea,
            PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE checkpoint_writes (
            thread_id     text NOT NULL,
            checkpoint_ns text NOT NULL DEFAULT '',
            checkpoint_id text NOT NULL,
            task_id       text NOT NULL,
            idx           integer NOT NULL,
            channel       text NOT NULL,
            type          text,
            blob          bytea NOT NULL,
            task_path     text NOT NULL DEFAULT '',
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
        )
        """
    )
    for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
        op.execute(f"CREATE INDEX {table}_thread_id_idx ON {table} (thread_id)")
    op.execute(
        "REVOKE ALL ON checkpoint_migrations, checkpoints, checkpoint_blobs, checkpoint_writes "
        "FROM PUBLIC"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON checkpoints, checkpoint_writes TO relay_app")
    op.execute("GRANT SELECT, INSERT ON checkpoint_blobs TO relay_app")


def downgrade() -> None:
    op.execute("DROP TABLE checkpoint_writes, checkpoint_blobs, checkpoints, checkpoint_migrations")
    # Fails if an escalation with a new reason exists: history is never rewritten to fit.
    _allow_reasons(OLD_REASONS)

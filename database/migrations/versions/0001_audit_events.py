"""Append-only audit_events (design §6.9) and the pgvector extension.

Roles are created by relayops.db.roles (run before this migration); here we only grant.
Downgrade drops the table and trigger function but never roles: roles are shared by the
dev and test databases on the Neon branch.

Safety-critical: lead engineer only (AGENTS.md §5).

Revision ID: 0001
Revises:
Create Date: 2026-11-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUDIT_WRITERS = ("relay_app", "relay_tools", "relay_approver")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.execute(
        """
        CREATE TABLE audit_events (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            run_id      uuid NULL,
            actor       text NOT NULL CHECK (actor <> ''),
            event_type  text NOT NULL CHECK (event_type <> ''),
            payload     jsonb NOT NULL DEFAULT '{}'::jsonb
        )
        """
    )
    op.execute("CREATE INDEX audit_events_run_id_occurred_at ON audit_events (run_id, occurred_at)")

    # The trigger blocks changes even for the owner; grants block them for runtime roles.
    op.execute(
        """
        CREATE FUNCTION reject_audit_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only';
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_events_no_update_delete BEFORE UPDATE OR DELETE ON audit_events "
        "FOR EACH ROW EXECUTE FUNCTION reject_audit_change()"
    )
    op.execute(
        "CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events "
        "FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_change()"
    )

    op.execute("REVOKE ALL ON audit_events FROM PUBLIC")
    for role in AUDIT_WRITERS:
        op.execute(f'GRANT SELECT, INSERT ON audit_events TO "{role}"')
    # relay_readonly gets nothing here: it reads knowledge tables only (design §6.8).


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS audit_events")
    op.execute("DROP FUNCTION IF EXISTS reject_audit_change()")

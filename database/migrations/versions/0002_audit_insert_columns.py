"""Limit audit_events INSERT to the columns writers may set.

Writers could previously supply occurred_at and backdate events. Column-level INSERT
leaves id and occurred_at to the database. Written as literal statements (no string
building), per AGENTS.md.

Safety-critical: lead engineer only (AGENTS.md §5).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("REVOKE INSERT ON audit_events FROM relay_app, relay_tools, relay_approver")
    op.execute(
        "GRANT INSERT (run_id, actor, event_type, payload) ON audit_events "
        "TO relay_app, relay_tools, relay_approver"
    )


def downgrade() -> None:
    op.execute(
        "REVOKE INSERT (run_id, actor, event_type, payload) ON audit_events "
        "FROM relay_app, relay_tools, relay_approver"
    )
    op.execute("GRANT INSERT ON audit_events TO relay_app, relay_tools, relay_approver")

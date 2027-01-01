"""Who is looking after a ticket. Information for people: no rule, tool or gate reads it.

Safety-critical (grants): lead engineer only (AGENTS.md §5).

Revision ID: 0009
Revises: 0008
Create Date: 2027-01-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE tickets ADD COLUMN assigned_staff_id bigint NULL REFERENCES staff (id)")
    op.execute("CREATE INDEX tickets_assigned_staff_id_idx ON tickets (assigned_staff_id)")
    op.execute("GRANT UPDATE (assigned_staff_id) ON tickets TO relay_app")


def downgrade() -> None:
    op.execute("ALTER TABLE tickets DROP COLUMN assigned_staff_id")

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


# Migration 0007 protects `proposal.*` in the same way. Without this the tool server, which may
# add events of its own, could claim that a person changed an assignment.
GUARD_TICKET_EVENTS = """
CREATE FUNCTION public.guard_ticket_events() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF (NEW.event_type LIKE 'ticket.%' OR NEW.actor = 'console')
       AND current_user <> 'relay_app' THEN
        RAISE EXCEPTION 'only the API may write ticket events' USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END
$$
"""


def upgrade() -> None:
    op.execute("ALTER TABLE tickets ADD COLUMN assigned_staff_id bigint NULL REFERENCES staff (id)")
    op.execute("CREATE INDEX tickets_assigned_staff_id_idx ON tickets (assigned_staff_id)")
    op.execute("GRANT UPDATE (assigned_staff_id) ON tickets TO relay_app")
    op.execute(GUARD_TICKET_EVENTS)
    op.execute("REVOKE ALL ON FUNCTION public.guard_ticket_events() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER audit_events_guard_ticket_events BEFORE INSERT ON audit_events "
        "FOR EACH ROW EXECUTE FUNCTION public.guard_ticket_events()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_events_guard_ticket_events ON audit_events")
    op.execute("DROP FUNCTION public.guard_ticket_events()")
    op.execute("ALTER TABLE tickets DROP COLUMN assigned_staff_id")

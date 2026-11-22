"""Exact privilege matrix for the Phase 2 tables (docs/security/permissions.md).

Table-driven so an accidental over-grant fails as surely as a missing grant.
"""

import pytest
from sqlalchemy import Connection, Engine, text

pytestmark = pytest.mark.integration

ROLES = ("relay_app", "relay_readonly", "relay_tools", "relay_approver", "relay_executor")
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
OPERATIONAL = ("customers", "accounts", "cards", "transactions")
KNOWLEDGE = ("knowledge_documents", "knowledge_chunks")

# Table-level privileges each role must have; everything not listed must be absent.
EXPECTED: dict[str, dict[str, set[str]]] = {
    **{
        t: {"relay_app": {"SELECT"}, "relay_tools": {"SELECT"}, "relay_executor": {"SELECT"}}
        for t in OPERATIONAL
    },
    "disputes": {"relay_app": {"SELECT"}, "relay_tools": {"SELECT"}},
    "intents": {"relay_app": {"SELECT"}, "relay_tools": {"SELECT"}},
    "tickets": {
        "relay_app": {"SELECT", "INSERT"},
        "relay_tools": {"SELECT"},
        "relay_executor": {"SELECT"},
    },
    "ticket_messages": {"relay_app": {"SELECT", "INSERT"}, "relay_tools": {"SELECT"}},
    "staff": {"relay_app": {"SELECT"}, "relay_approver": {"SELECT"}, "relay_executor": {"SELECT"}},
    **{
        t: {"relay_app": {"SELECT"}, "relay_readonly": {"SELECT"}, "relay_tools": {"SELECT"}}
        for t in KNOWLEDGE
    },
}

TICKET_UPDATE_COLUMNS = {
    "status",
    "intent_id",
    "intent_confidence",
    "transaction_id",
    "first_response_due_at",
    "resolution_due_at",
}


def actual_privileges(conn: Connection) -> dict[str, dict[str, set[str]]]:
    """Every (table, role, privilege) that holds, from one round trip to the database."""
    rows = conn.execute(
        text(
            "SELECT t.table_name, r.role, p.privilege "
            "FROM unnest(CAST(:tables AS text[])) AS t(table_name) "
            "CROSS JOIN unnest(CAST(:roles AS text[])) AS r(role) "
            "CROSS JOIN unnest(CAST(:privileges AS text[])) AS p(privilege) "
            "WHERE has_table_privilege(r.role, t.table_name, p.privilege)"
        ),
        {"tables": list(EXPECTED), "roles": list(ROLES), "privileges": list(PRIVILEGES)},
    ).all()
    found: dict[str, dict[str, set[str]]] = {table: {} for table in EXPECTED}
    for table, role, privilege in rows:
        found[table].setdefault(role, set()).add(privilege)
    return found


def test_grant_matrix(owner_engine: Engine) -> None:
    """Exact match: a missing grant and an extra grant both fail.

    relay_app's UPDATE on tickets is column-level, so it does not show up as a
    table-level privilege; test_ticket_update_is_column_limited covers it.
    """
    with owner_engine.connect() as conn:
        assert actual_privileges(conn) == EXPECTED


def test_ticket_update_is_column_limited(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        columns = (
            conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'tickets'"
                )
            )
            .scalars()
            .all()
        )
        updatable = {
            column
            for column in columns
            if conn.execute(
                text("SELECT has_column_privilege('relay_app', 'tickets', :c, 'UPDATE')"),
                {"c": column},
            ).scalar_one()
        }

    assert updatable == TICKET_UPDATE_COLUMNS

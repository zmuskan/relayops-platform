"""Exact privilege matrix for the Phase 2 tables (docs/security/permissions.md).

Table-driven so an accidental over-grant fails as surely as a missing grant.
"""

from collections.abc import Callable

import pytest
from sqlalchemy import Connection, Engine, text

pytestmark = pytest.mark.integration

ROLES = ("relay_app", "relay_readonly", "relay_tools", "relay_approver", "relay_executor")
PRIVILEGES = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "DELETE",
    "TRUNCATE",
    "REFERENCES",
    "TRIGGER",
    "MAINTAIN",
)
COLUMN_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "REFERENCES")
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


def test_no_unexpected_column_privileges(owner_engine: Engine) -> None:
    """Column-level grants hide from has_table_privilege; has_any_column_privilege sees them."""
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT t.table_name, r.role, p.privilege "
                "FROM unnest(CAST(:tables AS text[])) AS t(table_name) "
                "CROSS JOIN unnest(CAST(:roles AS text[])) AS r(role) "
                "CROSS JOIN unnest(CAST(:privileges AS text[])) AS p(privilege) "
                "WHERE has_any_column_privilege(r.role, t.table_name, p.privilege)"
            ),
            {
                "tables": list(EXPECTED),
                "roles": list(ROLES),
                "privileges": list(COLUMN_PRIVILEGES),
            },
        ).all()
    found = {(table, role, privilege) for table, role, privilege in rows}
    expected = {
        (table, role, privilege)
        for table, by_role in EXPECTED.items()
        for role, privileges in by_role.items()
        for privilege in privileges
        if privilege in COLUMN_PRIVILEGES
    } | {("tickets", "relay_app", "UPDATE")}

    assert found == expected


def test_ticket_update_is_column_limited(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        updatable = set(
            conn.execute(
                text(
                    "SELECT c.column_name FROM information_schema.columns c "
                    "WHERE c.table_schema = 'public' AND c.table_name = 'tickets' "
                    "AND has_column_privilege('relay_app', 'tickets', c.column_name, 'UPDATE')"
                )
            )
            .scalars()
            .all()
        )

    assert updatable == TICKET_UPDATE_COLUMNS


def test_relay_app_can_insert_ticket_and_message_without_sequence_grant(
    role_engine: Callable[[str], Engine],
) -> None:
    """Identity columns need no separate sequence privilege; prove it as relay_app."""
    with role_engine("relay_app").connect() as conn:
        trans = conn.begin()
        try:
            ticket_id = conn.execute(
                text(
                    "INSERT INTO tickets (ticket_code, customer_id, subject, status, opened_at) "
                    "SELECT 'TCK-GRANT-TEST', id, 'grant test', 'open', now() "
                    "FROM customers WHERE customer_code = 'CUST-0001' RETURNING id"
                )
            ).scalar_one()
            message_id = conn.execute(
                text(
                    "INSERT INTO ticket_messages (ticket_id, sender, body, sent_at) "
                    "VALUES (:ticket_id, 'customer', 'hello', now()) RETURNING id"
                ),
                {"ticket_id": ticket_id},
            ).scalar_one()
        finally:
            trans.rollback()

    assert ticket_id and message_id

"""Exact privilege matrix for the Phase 2 and Phase 5 tables (docs/security/permissions.md).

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
    "agent_runs": {"relay_app": {"SELECT", "INSERT"}, "relay_tools": {"SELECT"}},
    "tool_invocations": {"relay_app": {"SELECT", "INSERT"}, "relay_tools": {"SELECT"}},
    "action_proposals": {
        "relay_app": {"SELECT"},
        "relay_tools": {"SELECT"},
        "relay_approver": {"SELECT"},
        "relay_executor": {"SELECT"},
    },
    "approvals": {
        "relay_app": {"SELECT"},
        "relay_tools": {"SELECT"},
        "relay_approver": {"SELECT"},
        "relay_executor": {"SELECT"},
    },
    "escalations": {"relay_app": {"SELECT"}, "relay_tools": {"SELECT"}},
    # No DELETE: a run's saved history is never pruned.
    "checkpoints": {"relay_app": {"SELECT", "INSERT", "UPDATE"}},
    "checkpoint_writes": {"relay_app": {"SELECT", "INSERT", "UPDATE"}},
    "checkpoint_blobs": {"relay_app": {"SELECT", "INSERT"}},
    "checkpoint_migrations": {},
    "audit_events": {
        "relay_app": {"SELECT"},
        "relay_tools": {"SELECT"},
        "relay_approver": {"SELECT"},
    },
}

AUDIT_COLUMNS = {"run_id", "actor", "event_type", "payload"}

# Column-limited grants: (table, role, privilege) -> exactly these columns.
COLUMN_GRANTS: dict[tuple[str, str, str], set[str]] = {
    ("tickets", "relay_app", "UPDATE"): {
        "status",
        "intent_id",
        "intent_confidence",
        "transaction_id",
        "first_response_due_at",
        "resolution_due_at",
        "assigned_staff_id",
    },
    ("action_proposals", "relay_tools", "INSERT"): {
        "run_id",
        "ticket_id",
        "action_type",
        "transaction_id",
        "card_id",
    },
    ("agent_runs", "relay_app", "UPDATE"): {
        "status",
        "failure_reason",
        "model_id",
        "finished_at",
        "input_tokens",
        "output_tokens",
        "cost_usd_micros",
        "final_state",
        "awaiting_proposal_id",
    },
    ("escalations", "relay_tools", "INSERT"): {"run_id", "ticket_id", "reason"},
    ("action_proposals", "relay_executor", "UPDATE"): {
        "status",
        "executed_at",
        "execution_result",
    },
    ("approvals", "relay_executor", "INSERT"): {
        "proposal_id",
        "staff_id",
        "decision",
        "params_hash",
        "note",
        "decided_at",
    },
    ("transactions", "relay_executor", "INSERT"): {
        "account_id",
        "direction",
        "amount_paise",
        "rail",
        "status",
        "reference",
        "counterparty",
        "merchant",
        "reverses_transaction_id",
        "posted_at",
        "created_at",
        "updated_at",
    },
    ("transactions", "relay_executor", "UPDATE"): {"status", "updated_at"},
    ("cards", "relay_executor", "UPDATE"): {"status", "blocked_reason"},
    **{
        ("audit_events", role, "INSERT"): AUDIT_COLUMNS
        for role in ("relay_app", "relay_tools", "relay_approver", "relay_executor")
    },
}

# EXECUTE on each function of the approval gate; every other role must be refused.
FUNCTION_GRANTS = {
    "record_decision(bigint,bigint,text,text)": {"relay_approver", "relay_executor"},
    "expire_proposals()": {"relay_app", "relay_executor"},
    "execute_approved_action(bigint)": {"relay_tools", "relay_executor"},
    "proposal_refusal(text,bigint,bigint,bigint)": {"relay_tools", "relay_executor"},
    "proposal_params_hash(text,bigint,bigint,bigint)": {"relay_tools", "relay_executor"},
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
    } | set(COLUMN_GRANTS)

    assert found == expected


@pytest.mark.parametrize("grant", COLUMN_GRANTS, ids="-".join)
def test_column_grants_are_exact(owner_engine: Engine, grant: tuple[str, str, str]) -> None:
    table, role, privilege = grant
    with owner_engine.connect() as conn:
        columns = set(
            conn.execute(
                text(
                    "SELECT c.column_name FROM information_schema.columns c "
                    "WHERE c.table_schema = 'public' AND c.table_name = :table "
                    "AND has_column_privilege(:role, :table, c.column_name, :privilege)"
                ),
                {"table": table, "role": role, "privilege": privilege},
            ).scalars()
        )

    assert columns == COLUMN_GRANTS[grant]


@pytest.mark.parametrize("signature", FUNCTION_GRANTS)
def test_function_execute_is_limited(owner_engine: Engine, signature: str) -> None:
    with owner_engine.connect() as conn:
        allowed = set(
            conn.execute(
                text(
                    "SELECT r FROM unnest(CAST(:roles AS text[])) AS r "
                    "WHERE has_function_privilege(r, :signature, 'EXECUTE')"
                ),
                {"roles": list(ROLES), "signature": signature},
            ).scalars()
        )

    assert allowed == FUNCTION_GRANTS[signature]


def test_gate_functions_run_as_the_nologin_role_with_a_safe_search_path(
    owner_engine: Engine,
) -> None:
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT p.proname, r.rolname, p.proconfig FROM pg_proc p "
                "JOIN pg_roles r ON r.oid = p.proowner "
                "WHERE p.pronamespace = 'public'::regnamespace AND p.prosecdef"
            )
        ).all()

    assert {row.proname: (row.rolname, row.proconfig) for row in rows} == {
        name: ("relay_executor", ["search_path=pg_catalog, pg_temp"])
        for name in ("record_decision", "expire_proposals", "execute_approved_action")
    }


def test_no_runtime_role_can_create_temporary_or_permanent_objects(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        able = conn.execute(
            text(
                "SELECT r FROM unnest(CAST(:roles AS text[])) AS r "
                "WHERE has_database_privilege(r, current_database(), 'TEMPORARY') "
                "OR has_database_privilege(r, current_database(), 'CREATE') "
                "OR has_schema_privilege(r, 'public', 'CREATE')"
            ),
            {"roles": list(ROLES)},
        ).scalars()

        assert able.all() == []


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

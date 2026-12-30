"""Adversarial QA of Phase 5. Several targets per customer: test_phase5_edges.py."""

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from relayops.mcp_server.server import build_server
from tests.integration.bank import Bank
from tests.integration.test_approval_gate import Gate
from tests.integration.test_tool_gateway import Agent, no_policies

pytestmark = pytest.mark.integration

RoleEngine = Callable[[str], Engine]


@pytest.fixture
def gate(role_engine: RoleEngine, bank: Bank) -> Gate:
    return Gate(role_engine, bank)


def test_attack_foreign_transaction_answers_with_own_proposal(gate: Gate, bank: Bank) -> None:
    case, victim = bank.case(), bank.case()
    gate.proposal_id(case)
    foreign = type(case)(**{**case.__dict__, "transaction_id": victim.transaction_id})

    result = gate.propose(foreign)

    assert result.status == "refused", result


@pytest.mark.parametrize(
    ("role", "actor", "event"),
    [
        ("relay_tools", "database", "proposal.executed"),
        ("relay_tools", "staff", "proposal.approved"),
        ("relay_app", "staff", "proposal.approved"),
        ("relay_app", "agent", "proposal.executed"),
        ("relay_approver", "database", "note"),
    ],
)
def test_attack_forged_gate_audit_event(
    role_engine: RoleEngine, bank: Bank, role: str, actor: str, event: str
) -> None:
    case = bank.case()

    with pytest.raises(DBAPIError), role_engine(role).begin() as conn:
        conn.execute(
            text("INSERT INTO audit_events (run_id, actor, event_type) VALUES (:r, :a, :e)"),
            {"r": case.run_id, "a": actor, "e": event},
        )


def test_attack_deeply_nested_argument_is_still_logged(role_engine: RoleEngine, bank: Bank) -> None:
    value: Any = []
    for _ in range(5000):
        value = [value]
    server = build_server(role_engine("relay_tools"), no_policies)
    agent = Agent(role_engine("relay_app"), server, bank.case())

    outcome = agent.call("investigate", "create_escalation", junk=value)

    assert outcome.error == "tool_not_allowed"
    assert len(agent.rows()) == 1


def test_attack_rolled_back_refusal_still_leaves_the_servers_audit_row(
    gate: Gate, bank: Bank, role_engine: RoleEngine
) -> None:
    """relay_tools can discard the function's own row by rolling back; the server's remains."""
    case = bank.case()
    proposal_id = gate.proposal_id(case)
    server = build_server(role_engine("relay_tools"), no_policies)

    Agent(gate.app, server, case).call(
        "execute", "execute_approved_action", proposal_id=proposal_id
    )

    assert [e.event_type for e in bank.events(case.run_id)] == [
        "proposal.execution_refused",
        "mcp.tool_call",
    ]

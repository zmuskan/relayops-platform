"""QA edge cases for Phase 5: several targets per customer, IST dates, boundaries."""

from datetime import datetime

import pytest

from relayops.core.calendar import IST
from relayops.db.approvals import record_decision
from relayops.db.tables import accounts, agent_runs, cards
from tests.integration.bank import NOW, Bank
from tests.integration.test_mcp_server import RoleEngine, Server

pytestmark = pytest.mark.integration


@pytest.fixture
def server(role_engine: RoleEngine) -> Server:
    return Server(role_engine("relay_tools"))


def test_second_failed_transfer_gets_its_own_proposal(server: Server, bank: Bank) -> None:
    case = bank.case()
    other = bank.transaction(case.account_id, amount_paise=12_300)
    run = str(case.run_id)
    first = server.call(
        "propose_refund", run_id=run, action_type="reversal", transaction_id=case.transaction_id
    )
    second = server.call("propose_refund", run_id=run, action_type="reversal", transaction_id=other)
    assert second["proposal_id"] != first["proposal_id"]
    assert second["amount_paise"] == 12_300


def test_second_blocked_card_gets_its_own_proposal(server: Server, bank: Bank) -> None:
    case = bank.case()
    other = bank._insert(
        cards,
        account_id=case.account_id,
        last4="9999",
        status="blocked",
        blocked_reason="wrong_pin_attempts",
        issued_at=NOW,
    )
    run = str(case.run_id)
    first = server.call(
        "propose_refund", run_id=run, action_type="card_unblock", card_id=case.card_id
    )
    second = server.call("propose_refund", run_id=run, action_type="card_unblock", card_id=other)
    assert second["proposal_id"] != first["proposal_id"]


def test_history_since_starts_at_ist_midnight(server: Server, bank: Bank) -> None:
    case = bank.case()
    before = datetime(2030, 1, 9, 23, 59, 59, tzinfo=IST)
    midnight = datetime(2030, 1, 10, 0, 0, tzinfo=IST)
    bank.transaction(case.account_id, created_at=before, updated_at=before, posted_at=before)
    wanted = bank.transaction(
        case.account_id, created_at=midnight, updated_at=midnight, posted_at=midnight
    )
    result = server.call(
        "get_transaction_history",
        customer_id=case.customer_id,
        account_id=case.account_id,
        since="2030-01-10",
    )
    assert [t["transaction_id"] for t in result["transactions"]] == [wanted]


def test_profile_lists_every_account_and_no_cards(server: Server, bank: Bank) -> None:
    case = bank.case()
    bank.set(cards, case.card_id, account_id=bank.case().account_id)
    bank._insert(
        accounts,
        customer_id=case.customer_id,
        account_number=f"X{case.customer_id}0000",
        account_type="savings",
        status="closed",
        opening_balance_paise=0,
        opened_at=NOW,
    )
    profile = server.call("get_customer_profile", customer_id=case.customer_id)["profile"]
    assert len(profile["accounts"]) == 2
    assert profile["cards"] == []


def test_closed_account_is_readable_but_not_actionable(server: Server, bank: Bank) -> None:
    case = bank.case(account_status="closed")
    summary = server.call(
        "get_account_summary", customer_id=case.customer_id, account_id=case.account_id
    )
    proposal = server.call(
        "propose_refund",
        run_id=str(case.run_id),
        action_type="reversal",
        transaction_id=case.transaction_id,
    )
    assert summary["account"]["status"] == "closed"
    assert proposal["reason"] == "account_closed"


def test_exactly_fifty_thousand_rupees_needs_a_supervisor(
    server: Server, bank: Bank, role_engine: RoleEngine
) -> None:
    case = bank.case(amount_paise=5_000_000)
    proposal = server.call(
        "propose_refund",
        run_id=str(case.run_id),
        action_type="reversal",
        transaction_id=case.transaction_id,
    )
    approver = role_engine("relay_approver")
    agent = record_decision(approver, proposal["proposal_id"], bank.staff_id(), "approve", None)
    boss = record_decision(
        approver, proposal["proposal_id"], bank.staff_id("supervisor"), "approve", None
    )
    assert (agent.reason, boss.reason) == ("needs_supervisor", "ok")


@pytest.mark.parametrize("status", ["completed", "failed", "escalated"])
def test_finished_run_cannot_open_a_proposal(server: Server, bank: Bank, status: str) -> None:
    case = bank.case()
    bank.set(agent_runs, case.run_id, status=status, finished_at=NOW)
    result = server.ask(
        lambda c: c.call_tool(
            "propose_refund",
            {
                "run_id": str(case.run_id),
                "action_type": "reversal",
                "transaction_id": case.transaction_id,
            },
        )
    )
    assert result.is_error or result.structured_content["status"] == "refused"


def test_executed_reversal_is_not_reported_for_a_different_transfer(
    server: Server, bank: Bank, role_engine: RoleEngine
) -> None:
    case = bank.case()
    run = str(case.run_id)
    first = server.call(
        "propose_refund", run_id=run, action_type="reversal", transaction_id=case.transaction_id
    )
    record_decision(
        role_engine("relay_approver"), first["proposal_id"], bank.staff_id(), "approve", None
    )
    server.call("execute_approved_action", run_id=run, proposal_id=first["proposal_id"])
    other = bank.transaction(case.account_id, amount_paise=12_300)

    second = server.call("propose_refund", run_id=run, action_type="reversal", transaction_id=other)

    assert second["status"] == "pending_approval"
    assert bank.credits_for(other) == []

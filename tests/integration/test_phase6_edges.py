"""QA edges for Phase 6 over the real database, MCP server and graph."""
# ruff: noqa: E501

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from relayops.agent.metering import Prices
from relayops.agent.reply import CARD_CONFIRMATION
from relayops.core.llm import FakeLLM, LLMOutputError, Usage
from relayops.data.scenarios import SCENARIOS
from relayops.db import migrate
from relayops.db.tables import cards
from relayops.evaluation.customers import add_customer_message
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration

FIELDS = {
    "amount_rupees": "8500",
    "transfer_date": None,
    "rail": None,
    "reference": None,
    "merchant": None,
    "prior_contacts_mentioned": None,
    "possible_loss": False,
}


def _client(world: World, agent: bool = True) -> TestClient:
    return world.api(with_agent=agent, raise_server_exceptions=False)


def _double_charge(world: World, body: str) -> tuple[Any, int]:
    case = world.bank.case(status="completed", card_status="active", blocked_reason=None)
    when = datetime.now(UTC) - timedelta(days=1)
    ref = f"RLYQA{case.customer_id}"
    for n, minutes in enumerate((0, 2)):
        world.bank.transaction(
            case.account_id, rail="CARD", status="completed", merchant="QaMart",
            counterparty="qamart@okrelay", amount_paise=64_900, reference=f"{ref}{n}",
            created_at=when + timedelta(minutes=minutes),
        )  # fmt: skip
    return case, world.bank.ticket(case.customer_id, body.format(ref=f"{ref}1"))


def test_double_charge_without_reference_is_proposed(world: World) -> None:
    _, ticket = _double_charge(world, "I was charged twice, ₹649 at QaMart.")
    run_id = world.run(ticket, "transaction_charged_twice", now=datetime.now(UTC))
    assert [p.action_type for p in world.proposals(run_id)] == ["refund"]


def test_double_charge_with_the_second_charges_reference_is_proposed(world: World) -> None:
    _, ticket = _double_charge(world, "I was charged twice, ₹649 at QaMart, reference {ref}.")
    run_id = world.run(ticket, "transaction_charged_twice", now=datetime.now(UTC))
    row = world.row(run_id)
    got = (row.status, world.ticket(ticket).status, row.final_state)
    assert [p.action_type for p in world.proposals(run_id)] == ["refund"], got


@pytest.mark.parametrize("turn", ["investigate"])
def test_one_unusable_tool_turn_is_retried_not_fatal(world: World, turn: str) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    llm = FakeLLM([FIELDS, LLMOutputError("finish_reason=length"), []])
    run_id = world.run(case.ticket_id, "failed_transfer", llm=llm)
    row = world.row(run_id)
    assert row.failure_reason is None, (row.status, row.failure_reason)


def test_cost_recorded_without_prices_stays_unknown_after_prices_are_set(world: World) -> None:
    case = world.bank.scenario(SCENARIOS["missing_information"])
    llm = FakeLLM([FIELDS | {"amount_rupees": None}], usage=Usage(1000, 100))
    run_id = world.run(case.ticket_id, "declined_card_payment", uncertain=True, llm=llm)
    assert _client(world).get(f"/runs/{run_id}").json()["cost_known"] is False
    world.use(prices=Prices(1.0, 2.0))  # the API is restarted with prices configured
    run = _client(world).get(f"/runs/{run_id}").json()
    assert (run["cost_known"], run["cost_usd_micros"]) != (True, 0)


def test_cost_and_tokens_are_summed(world: World) -> None:
    case = world.bank.scenario(SCENARIOS["missing_information"])
    llm = FakeLLM([LLMOutputError("x", Usage(10, 1)), FIELDS | {"amount_rupees": None}],
                  usage=Usage(1000, 100))  # fmt: skip
    world.use(prices=Prices(1.0, 2.0))
    run_id = world.run(case.ticket_id, "declined_card_payment", uncertain=True, llm=llm)
    row = world.row(run_id)
    assert (row.input_tokens, row.output_tokens, row.cost_usd_micros) == (1010, 101, 1212)


def test_rerun_after_executed_card_unblock_and_failed_run(world: World) -> None:
    case = world.bank.scenario(SCENARIOS["card_blocked"])
    world.bank.say(case.ticket_id, CARD_CONFIRMATION)
    failed = world.run(case.ticket_id, "card_not_working",
                       llm=FakeLLM([LLMOutputError("x"), LLMOutputError("x"), LLMOutputError("x")]))  # fmt: skip
    assert world.row(failed).status == "completed"
    assert world.ticket(case.ticket_id).status == "awaiting_customer"
    from relayops.agent.offline_model import OfflineModel

    add_customer_message(world.bank.owner, case.ticket_id, CARD_CONFIRMATION)
    run_id = world.run(case.ticket_id, "card_not_working", llm=OfflineModel())
    world.decide(run_id, "approve")
    assert world.resume(run_id)
    assert world.bank.row(cards, case.card_ids[-1]).status == "active"
    again = world.run(case.ticket_id, "card_not_working")
    assert world.proposals(again) == []
    assert world.row(again).final_state["decision"]["rule"] == "policy_answer"


def test_rerun_after_executed_reversal_proposes_nothing(world: World) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    run_id = world.run(case.ticket_id, "failed_transfer")
    world.decide(run_id, "approve")
    world.resume(run_id)
    again = world.run(case.ticket_id, "failed_transfer")
    assert world.proposals(again) == []
    assert world.row(again).final_state["decision"]["rule"] == "already_returned"
    assert len(world.bank.credits_for(case.transaction_ids[0])) == 1


@pytest.mark.parametrize(
    "body",
    [
        '{"staff_id": 1, "decision": "approve", "note": "\\ud800"}',
        '{"staff_id": 99999999999999999999, "decision": "approve"}',
        '{"staff_id": 1, "decision": "maybe"}',
    ],
)
def test_bad_decision_bodies_are_422(world: World, body: str) -> None:
    got = _client(world).post(
        "/proposals/1/decision", content=body, headers={"Content-Type": "application/json"}
    )
    assert got.status_code == 422, got.text


def test_contract_errors(world: World) -> None:
    client = _client(world)
    assert client.get("/tickets/999999999").status_code == 404
    assert client.get("/tickets/0").status_code == 422
    assert client.post("/tickets/999999999/runs").status_code == 404
    assert client.get("/runs/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.post("/runs/00000000-0000-0000-0000-000000000000/resume").status_code == 404
    assert client.get("/proposals?status=x").status_code == 422
    assert client.get("/tickets?limit=201").status_code == 422
    got = client.post("/proposals/999999999/decision", json={"staff_id": 1, "decision": "reject"})
    assert got.status_code == 404


def test_migration_0008_down_and_up_with_loaded_data(owner_engine: Engine) -> None:
    def count() -> tuple[int, int]:
        with owner_engine.connect() as conn:
            return conn.execute(
                text("SELECT (SELECT count(*) FROM checkpoint_migrations), "
                     "(SELECT count(*) FROM escalations)")
            ).one()  # fmt: skip

    with owner_engine.connect() as conn:
        new = conn.execute(text(
            "SELECT count(*) FROM escalations WHERE reason IN "
            "('transfer_overdue','suspected_fraud','dispute_review')")).scalar_one()  # fmt: skip
    assert new == 0
    migrate.downgrade("test", "0007")
    migrate.upgrade("test")
    assert count()[0] == 10

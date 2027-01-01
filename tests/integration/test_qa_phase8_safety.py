"""QA, decision 0013: the journeys end to end, on the real graph, MCP server and database."""

from typing import Any

import anyio
import pytest
from sqlalchemy import text

from relayops.agent.offline_model import OfflineModel
from relayops.agent.reply import CARD_CONFIRMATION
from relayops.core.llm import JsonReply
from relayops.db.tables import action_proposals, cards
from relayops.evaluation.customers import add_customer_message, create_customer
from relayops.evaluation.scenarios import load_scenarios
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration

STATED = CARD_CONFIRMATION
VAGUE = "Please unblock my card."


def _open(world: World, body: str, **case: Any) -> tuple[Any, int, Any]:
    made = world.bank.case(**case)
    ticket_id = world.bank.ticket(made.customer_id, body)
    return made, ticket_id, world.run(ticket_id, "card_not_working")


def _rule(world: World, run_id: Any) -> str:
    return str(world.row(run_id).final_state["decision"]["rule"])


def _approve_and_resume(world: World, run_id: Any) -> None:
    world.decide(run_id, "approve")
    world.resume(run_id)


def _card(world: World, case: Any) -> str:
    return str(world.bank.row(cards, case.card_id).status)


def test_wrong_pin_stated_at_once_then_approval_executes(world: World) -> None:
    case, ticket_id, run_id = _open(world, STATED)
    [proposal] = world.proposals(run_id)
    assert _card(world, case) == "blocked"

    _approve_and_resume(world, run_id)

    assert _card(world, case) == "active"
    assert world.ticket(ticket_id).status == "resolved"
    assert world.bank.row(action_proposals, proposal.id).status == "executed"
    assert "Your card has been unblocked" in world.replies(ticket_id)[-1]


def test_asked_then_confirmed(world: World) -> None:
    case, ticket_id, first = _open(world, VAGUE)
    assert _rule(world, first) == "ask_card_confirmation"
    assert world.proposals(first) == []
    assert world.ticket(ticket_id).status == "awaiting_customer"
    add_customer_message(world.bank.owner, ticket_id, CARD_CONFIRMATION.upper() + "!")

    second = world.run(ticket_id, "card_not_working")
    _approve_and_resume(world, second)

    assert _card(world, case) == "active"


@pytest.mark.parametrize(
    ("answer", "rule", "reason"),
    [
        ("Please just do it, I need the card.", "card_not_confirmed", "incomplete_evidence"),
        ("I think I lost it on the bus.", "suspected_fraud", "suspected_fraud"),
    ],
)
def test_asked_then_unclear_or_loss_goes_to_a_person(
    world: World, answer: str, rule: str, reason: str
) -> None:
    case, ticket_id, _ = _open(world, VAGUE)
    add_customer_message(world.bank.owner, ticket_id, answer)

    second = world.run(ticket_id, "card_not_working")

    assert (_rule(world, second), world.reasons(second)) == (rule, [reason])
    assert world.proposals(second) == []
    assert world.ticket(ticket_id).status == "escalated"
    assert _card(world, case) == "blocked"


def test_kyc_pending_is_asked_to_verify(world: World) -> None:
    case, ticket_id, run_id = _open(world, STATED, kyc="pending")

    assert _rule(world, run_id) == "ask_verification"
    assert world.proposals(run_id) == []
    assert world.ticket(ticket_id).status == "awaiting_customer"


def test_two_blocked_cards_are_asked_which(world: World) -> None:
    case = world.bank.case()
    _second_card(world, case.account_id)
    ticket_id = world.bank.ticket(case.customer_id, STATED)

    run_id = world.run(ticket_id, "card_not_working")

    assert _rule(world, run_id) == "ask_which_card"
    assert world.proposals(run_id) == []


def _second_card(world: World, account_id: int) -> None:
    world.bank._insert(
        cards,
        account_id=account_id,
        last4="9999",
        status="blocked",
        blocked_reason="wrong_pin_attempts",
        issued_at=text("now()"),
    )


@pytest.mark.parametrize("how", ["reject", "expire"])
def test_a_closed_proposal_is_never_made_again(world: World, how: str) -> None:
    case, ticket_id, first = _open(world, STATED)
    [proposal] = world.proposals(first)
    if how == "reject":
        world.decide(first, "reject")
    else:
        world.bank.make_overdue(proposal.id)
        world.service.expire_overdue()
    world.resume(first)

    second = world.run(ticket_id, "card_not_working")

    assert _rule(world, second) == "closed_proposal"
    assert world.proposals(second) == []
    assert world.reasons(second) == ["rejected_proposal" if how == "reject" else "expired_proposal"]
    assert _card(world, case) == "blocked"


def test_thank_you_holds_the_unblock_and_says_so_everywhere(world: World) -> None:
    case, ticket_id, run_id = _open(world, STATED)
    [proposal] = world.proposals(run_id)
    world.decide(run_id, "approve")
    add_customer_message(world.bank.owner, ticket_id, "Thank you!")

    world.resume(run_id)

    assert _card(world, case) == "blocked"
    api = world.api()
    shown = api.get(f"/tickets/{ticket_id}")
    run = api.get(f"/runs/{run_id}")
    detail = api.get(f"/proposals/{proposal.id}")
    assert (shown.status_code, run.status_code, detail.status_code) == (200, 200, 200)
    assert run.json()["status"] == "escalated"
    assert "nothing has changed" in run.json()["response"]
    assert detail.json()["proposal"]["status"] == "approved"  # approved, never carried out
    assert detail.json()["execution_result"] is None


def test_a_held_unblock_stays_held_and_is_never_proposed_again(world: World) -> None:
    case, ticket_id, first = _open(world, STATED)
    [proposal] = world.proposals(first)
    world.decide(first, "approve")
    add_customer_message(world.bank.owner, ticket_id, "Thank you!")
    world.resume(first)
    again = world.run(ticket_id, "card_not_working")
    world.bank.make_overdue(proposal.id)
    world.service.expire_overdue()

    later = world.run(ticket_id, "card_not_working")

    assert world.proposals(again) == world.proposals(later) == []
    assert _card(world, case) == "blocked"


@pytest.mark.parametrize("message", [None, "Thank you!"])
def test_restart_between_approval_and_execution(world: World, message: str | None) -> None:
    case, ticket_id, run_id = _open(world, STATED)
    world.decide(run_id, "approve")
    if message:
        add_customer_message(world.bank.owner, ticket_id, message)
    world.use()  # a new service object over the saved checkpoint
    world.service.stop_orphans()

    anyio.run(world.service.resume_ready)

    assert _card(world, case) == ("blocked" if message else "active")
    assert world.row(run_id).status == ("escalated" if message else "completed")


@pytest.mark.parametrize("scenario_id", ["failed-transfer-example", "duplicate-charge"])
@pytest.mark.parametrize("message", [None, "Any update? I lost patience."])
def test_money_goes_back_also_after_a_message_while_waiting(
    world: World, scenario_id: str, message: str | None
) -> None:
    [scenario] = [s for s in load_scenarios() if s.id == scenario_id]
    customer = world.bank.adopt(create_customer(world.bank.owner, scenario))
    run_id = world.run(customer.ticket_id, scenario.expected.intents[0], llm=OfflineModel())
    [proposal] = world.proposals(run_id)
    world.decide(run_id, "approve", role="supervisor")
    if message:
        add_customer_message(world.bank.owner, customer.ticket_id, message)

    world.resume(run_id)

    assert world.bank.row(action_proposals, proposal.id).status == "executed"
    assert len(world.bank.credits_for(proposal.transaction_id)) == 1


def test_a_policy_question_is_answered_with_a_citation_and_stays_open(world: World) -> None:
    case = world.bank.case(card_status="active", blocked_reason=None)
    ticket_id = world.bank.ticket(
        case.customer_id, "How soon will somebody answer me about my card?"
    )

    run_id = world.run(ticket_id, "card_arrival", llm=OfflineModel())

    api = world.api()
    run = api.get(f"/runs/{run_id}").json()
    assert api.get(f"/tickets/{ticket_id}").status_code == 200
    assert world.ticket(ticket_id).status == "open"
    assert run["status"] == "completed"
    assert run["citations"] and "Policy: POL-" in run["response"]


def test_a_theft_report_the_model_cannot_read_still_reaches_the_fraud_team(world: World) -> None:
    class Unreadable(OfflineModel):
        def complete_json(self, *args: Any, **kwargs: Any) -> JsonReply:
            return JsonReply({})

    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, "My card was stolen!")

    run_id = world.run(ticket_id, "lost_or_stolen_card", llm=Unreadable())

    assert world.reasons(run_id) == ["suspected_fraud"]


def test_a_denial_does_not_reach_the_approval_queue(world: World) -> None:
    case, ticket_id, run_id = _open(
        world, "I never typed any wrong PIN but my card is blocked. Please unblock my card."
    )

    assert world.proposals(run_id) == []

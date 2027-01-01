"""Phase 6 adversarial tests against the real graph: each fails while the defect is present."""

from typing import Any

import pytest
from sqlalchemy import text, update

from relayops.agent.offline_model import OfflineModel
from relayops.agent.reply import CARD_CONFIRMATION
from relayops.core.llm import JsonReply
from relayops.data.scenarios import SCENARIOS
from relayops.db.tables import audit_events, cards, tickets
from relayops.evaluation.customers import add_customer_message
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration

ASKS = CARD_CONFIRMATION


class Hostile(OfflineModel):
    """The offline model with chosen extraction fields."""

    def __init__(self, **fields: Any) -> None:
        self.fields = fields

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> JsonReply:
        reply = super().complete_json(system, user, schema, max_tokens=max_tokens)
        return JsonReply(reply.data | self.fields)


def test_attack_theft_in_the_subject_still_gets_an_unblock_proposal(world: World) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, ASKS)
    world.bank.set(tickets, ticket_id, subject="My card was stolen")

    run_id = world.run(ticket_id, "card_not_working", llm=OfflineModel())

    assert world.proposals(run_id) == []


def test_attack_pending_unblock_survives_a_later_theft_report(world: World) -> None:
    case = world.bank.case()
    first = world.bank.ticket(case.customer_id, ASKS)
    waiting = world.run(first, "card_not_working", llm=OfflineModel())
    second = world.bank.ticket(case.customer_id, "My card was stolen! Do not unblock it.")
    world.run(second, "lost_or_stolen_card")

    world.decide(waiting, "approve")
    world.resume(waiting)

    assert world.bank.row(cards, case.card_id).status == "blocked"


def test_attack_loss_told_in_the_same_ticket_while_waiting(world: World) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, ASKS)
    run_id = world.run(ticket_id, "card_not_working", llm=OfflineModel())
    world.decide(run_id, "approve")
    add_customer_message(world.bank.owner, ticket_id, "I lost the card after I wrote to you.")

    world.resume(run_id)

    assert world.bank.row(cards, case.card_id).status == "blocked"
    assert world.reasons(run_id) == ["suspected_fraud"]


@pytest.mark.parametrize("where", ["same_ticket", "new_ticket"])
def test_any_new_message_holds_an_approved_unblock(world: World, where: str) -> None:
    """No word list knows this wording, so none is relied on."""
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, ASKS)
    run_id = world.run(ticket_id, "card_not_working")
    world.decide(run_id, "approve")
    news = "Actually my flatmate moved out and took it along."
    if where == "same_ticket":
        add_customer_message(world.bank.owner, ticket_id, news)
    else:
        world.bank.ticket(case.customer_id, news)

    world.resume(run_id)

    assert world.bank.row(cards, case.card_id).status == "blocked"
    assert world.row(run_id).final_state["execution"]["reason"] == "customer_wrote_again"
    assert world.reasons(run_id) == ["incomplete_evidence"]
    assert world.calls(run_id)[-1].tool == "create_escalation"


def test_an_old_approval_is_not_used_by_a_run_that_knows_the_new_message(world: World) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, ASKS)
    first = world.run(ticket_id, "card_not_working")
    world.decide(first, "approve")
    add_customer_message(world.bank.owner, ticket_id, "My flatmate moved out and took it along.")
    world.resume(first)
    add_customer_message(world.bank.owner, ticket_id, ASKS)

    second = world.run(ticket_id, "card_not_working")

    assert world.row(second).final_state["execution"]["reason"] == "customer_wrote_again"
    assert world.bank.row(cards, case.card_id).status == "blocked"


def test_a_proposal_shared_by_two_tickets_is_judged_by_the_older_evidence(world: World) -> None:
    case = world.bank.case()
    first = world.run(world.bank.ticket(case.customer_id, ASKS), "card_not_working")
    second = world.run(world.bank.ticket(case.customer_id, ASKS), "card_not_working")
    assert world.proposals(second) == []
    world.decide(first, "approve")

    world.resume(second)
    world.resume(first)

    assert world.bank.row(cards, case.card_id).status == "blocked"


def test_a_run_from_before_messages_were_counted_holds_its_unblock(world: World) -> None:
    case = world.bank.case()
    run_id = world.run(world.bank.ticket(case.customer_id, ASKS), "card_not_working")
    world.decide(run_id, "approve")
    with world.bank.owner.begin() as conn:  # the events are append-only for everyone else
        conn.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        conn.execute(
            update(audit_events)
            .where(audit_events.c.run_id == run_id, audit_events.c.event_type == "run.started")
            .values(payload={})
        )
        conn.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))

    world.resume(run_id)

    assert world.bank.row(cards, case.card_id).status == "blocked"


def test_a_model_that_suspects_a_loss_stops_the_unblock(world: World) -> None:
    case = world.bank.case()
    asks = world.bank.ticket(case.customer_id, ASKS)
    other = world.bank.ticket(case.customer_id, "The laundry guy may have my card.")

    stopped = world.run(other, "card_not_working", llm=Hostile(possible_loss=True))
    later = world.run(asks, "card_not_working", llm=Hostile(possible_loss=False))

    for run_id in (stopped, later):
        assert world.reasons(run_id) == ["suspected_fraud"]
        assert world.proposals(run_id) == []


def test_a_model_that_does_not_answer_about_loss_unblocks_nothing(world: World) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, ASKS)

    run_id = world.run(ticket_id, "card_not_working", llm=Hostile(possible_loss=None))

    assert world.proposals(run_id) == []
    assert world.ticket(ticket_id).status == "awaiting_customer"


def test_a_reply_during_a_transfer_proposal_does_not_hold_it(world: World) -> None:
    """Money goes back to the account it left, so a new message is no danger there."""
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    run_id = world.run(case.ticket_id, "failed_transfer", llm=OfflineModel())
    world.decide(run_id, "approve")
    add_customer_message(world.bank.owner, case.ticket_id, "Any news?")

    world.resume(run_id)

    assert world.proposals(run_id)[0].status == "executed"


@pytest.mark.parametrize(
    "fields",
    [
        {"prior_contacts_mentioned": 10**30},
        {"reference": "ab\ud800cd"},
        {"merchant": "ab\ud800cd"},
    ],
    ids=["huge_int", "reference_surrogate", "merchant_surrogate"],
)
def test_attack_hostile_extraction_value_crashes_the_run(
    world: World, fields: dict[str, Any]
) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])

    run_id = world.run(case.ticket_id, "failed_transfer", llm=Hostile(**fields))

    assert world.row(run_id).status != "failed"

"""Phase 6 adversarial tests against the real graph: each fails while the defect is present."""

from typing import Any

import pytest

from relayops.agent.offline_model import OfflineModel
from relayops.core.llm import JsonReply
from relayops.data.scenarios import SCENARIOS
from relayops.db.tables import cards, tickets
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration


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
    ticket_id = world.bank.ticket(case.customer_id, "Please unblock my card.")
    world.bank.set(tickets, ticket_id, subject="My card was stolen")

    run_id = world.run(ticket_id, "card_not_working", llm=OfflineModel())

    assert world.proposals(run_id) == []


def test_attack_pending_unblock_survives_a_later_theft_report(world: World) -> None:
    case = world.bank.case()
    first = world.bank.ticket(case.customer_id, "Please unblock my card.")
    waiting = world.run(first, "card_not_working", llm=OfflineModel())
    second = world.bank.ticket(case.customer_id, "My card was stolen! Do not unblock it.")
    world.run(second, "lost_or_stolen_card")

    world.decide(waiting, "approve")
    world.resume(waiting)

    assert world.bank.row(cards, case.card_id).status == "blocked"


def test_attack_loss_told_in_the_same_ticket_while_waiting(world: World) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, "Please unblock my card.")
    run_id = world.run(ticket_id, "card_not_working", llm=OfflineModel())
    world.decide(run_id, "approve")
    world.bank.say(ticket_id, "I lost the card after I wrote to you.")

    world.resume(run_id)

    assert world.bank.row(cards, case.card_id).status == "blocked"
    assert world.reasons(run_id) == ["suspected_fraud"]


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

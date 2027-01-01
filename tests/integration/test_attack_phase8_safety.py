"""Attacks on decision 0013. Each of them worked against its first version.

The model here is the offline one, which answers `possible_loss: false`, or a scripted one. So
these show what the code alone lets through; how a real model would answer is not known.
"""

from typing import Any

import pytest

from relayops.agent.offline_model import OfflineModel
from relayops.agent.reply import CARD_CONFIRMATION
from relayops.core.llm import JsonReply
from relayops.db.tables import cards, tickets
from relayops.evaluation.customers import add_customer_message
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration

ASKS = CARD_CONFIRMATION
BLOCKED = "Card blocked for wrong PIN attempts. "


class Suspects(OfflineModel):
    """The offline model with a chosen answer about loss."""

    def __init__(self, possible_loss: bool) -> None:
        self.possible_loss = possible_loss

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> JsonReply:
        reply = super().complete_json(system, user, schema, max_tokens=max_tokens)
        return JsonReply(reply.data | {"possible_loss": self.possible_loss})


@pytest.mark.parametrize(
    "message",
    [
        BLOCKED + "I didnt enter any PIN. Please unblock it.",
        BLOCKED + "I cant find my card. Please unblock it.",
        BLOCKED + "I never typed any PIN. Please unblock it.",
        BLOCKED + "The card is with my ex. Please unblock it.",
        BLOCKED + "I also see two withdrawals I know nothing about. Please unblock it.",
        BLOCKED + "My purse has vanished. Please unblock it.",
        "galat PIN se card block ho gaya. Card mere paas nahin hai. Unblock karo.",
    ],
    ids=["didnt", "cant_find", "never_typed", "with_ex", "withdrawals", "purse", "hindi"],
)
def test_attack_visible_sign_of_loss_still_gets_an_unblock(world: World, message: str) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, message)

    run_id = world.run(ticket_id, "card_not_working")

    assert world.proposals(run_id) == []


@pytest.mark.parametrize(
    "answer",
    [
        "No. I never typed a wrong PIN.",
        "Wrong PIN? No way, I was sleeping.",
        "The card is at my ex's flat. I had typed a wrong PIN before I moved out.",
    ],
    ids=["never", "asleep", "at_exs_flat"],
)
def test_attack_saying_no_to_the_confirmation_question_confirms_it(
    world: World, answer: str
) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, "My card is blocked, please unblock it.")
    world.run(ticket_id, "card_not_working")
    assert CARD_CONFIRMATION in world.replies(ticket_id)[-1]
    add_customer_message(world.bank.owner, ticket_id, answer)

    second = world.run(ticket_id, "card_not_working")

    assert world.proposals(second) == []


def test_attack_missing_card_told_in_another_open_ticket_is_ignored(world: World) -> None:
    """The word this check knows for the same ticket is not looked for in the other one."""
    case = world.bank.case()
    world.bank.ticket(case.customer_id, "I cannot find my card anywhere.")
    ticket_id = world.bank.ticket(case.customer_id, ASKS)

    run_id = world.run(ticket_id, "card_not_working")
    if world.proposals(run_id):
        world.decide(run_id, "approve")
        world.resume(run_id)

    assert world.bank.row(cards, case.card_id).status == "blocked"


def test_a_resolved_ticket_that_went_to_the_fraud_team_still_counts(world: World) -> None:
    case = world.bank.case()
    first = world.bank.ticket(case.customer_id, "The laundry man may have my card.")
    world.run(first, "card_not_working", llm=Suspects(True))
    world.bank.set(tickets, first, status="resolved")

    run_id = world.run(world.bank.ticket(case.customer_id, ASKS), "card_not_working")

    assert world.reasons(run_id) == ["suspected_fraud"]
    assert world.proposals(run_id) == []


def test_attack_a_rerun_forgets_that_the_model_suspected_a_loss(world: World) -> None:
    """The ticket is with the fraud team, yet a second answer from a model lifts the stop."""
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, ASKS)
    first = world.run(ticket_id, "card_not_working", llm=Suspects(True))
    assert world.reasons(first) == ["suspected_fraud"]

    second = world.run(ticket_id, "card_not_working", llm=Suspects(False))

    assert world.proposals(second) == []

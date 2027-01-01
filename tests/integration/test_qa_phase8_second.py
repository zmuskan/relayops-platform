"""QA, second pass on decision 0013. What a customer and staff see after an unclear answer."""

import pytest

from relayops.agent.reply import CARD_CONFIRMATION
from relayops.evaluation.customers import add_customer_message
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration

VAGUE = "Please unblock my card."


def _asked(world: World) -> tuple[int, int]:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, VAGUE)
    world.run(ticket_id, "card_not_working")
    assert CARD_CONFIRMATION in world.replies(ticket_id)[-1]
    return case.customer_id, ticket_id


def test_another_answer_goes_to_a_person_also_when_the_classifier_is_unsure(world: World) -> None:
    _, ticket_id = _asked(world)
    add_customer_message(world.bank.owner, ticket_id, "My cousin has it at the moment.")

    world.run(ticket_id, "card_not_working", uncertain=True)

    assert world.ticket(ticket_id).status == "escalated"


def test_an_unconfirmed_answer_also_counts_for_the_customers_next_ticket(world: World) -> None:
    customer_id, ticket_id = _asked(world)
    add_customer_message(world.bank.owner, ticket_id, "I never typed a wrong PIN.")
    world.run(ticket_id, "card_not_working")

    second = world.run(world.bank.ticket(customer_id, CARD_CONFIRMATION), "card_not_working")

    assert world.proposals(second) == []


def test_a_held_unblock_does_not_ask_the_customer_to_confirm_again(world: World) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, CARD_CONFIRMATION)
    first = world.run(ticket_id, "card_not_working")
    world.decide(first, "approve")
    add_customer_message(world.bank.owner, ticket_id, "Thank you!")
    world.resume(first)

    world.run(ticket_id, "card_not_working")

    assert CARD_CONFIRMATION not in world.replies(ticket_id)[-1]
    assert world.ticket(ticket_id).status == "escalated"

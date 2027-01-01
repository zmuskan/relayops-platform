"""Second attack on decision 0013 (commit b4eaaba): each one worked against it."""

import pytest

from relayops.agent.offline_model import OfflineModel
from relayops.agent.reply import CARD_CONFIRMATION
from relayops.db.tables import cards
from relayops.evaluation.customers import add_customer_message
from relayops.rag.retrieve import RetrievalError, RetrievalResult
from tests.integration.agent_world import World, policies
from tests.integration.test_attack_phase8_safety import Suspects

pytestmark = pytest.mark.integration

ASKS = "My card is blocked, please unblock it."


@pytest.mark.parametrize("denial_was_run", [True, False], ids=["escalated", "not_yet_read"])
def test_attack_a_new_ticket_undoes_a_denial(world: World, denial_was_run: bool) -> None:
    case = world.bank.case()
    first = world.bank.ticket(case.customer_id, ASKS)
    world.run(first, "card_not_working")
    add_customer_message(world.bank.owner, first, "No. I never typed a wrong PIN.")
    if denial_was_run:
        world.run(first, "card_not_working")

    second = world.run(world.bank.ticket(case.customer_id, CARD_CONFIRMATION), "card_not_working")

    assert world.proposals(second) == []


def test_attack_a_failed_run_forgets_that_the_model_suspected_a_loss(world: World) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, CARD_CONFIRMATION)

    def down(_: str) -> RetrievalResult:
        raise RetrievalError("down")

    world.use(retrieve=down)
    failed = world.run(ticket_id, "card_not_working", llm=Suspects(True))
    assert world.row(failed).status == "failed"
    world.use(retrieve=policies)

    second = world.run(ticket_id, "card_not_working", llm=OfflineModel())

    assert world.proposals(second) == []


def test_attack_a_message_after_the_unblock_is_told_the_card_is_still_blocked(
    world: World,
) -> None:
    case = world.bank.case()
    ticket_id = world.bank.ticket(case.customer_id, ASKS)
    world.run(ticket_id, "card_not_working")
    add_customer_message(world.bank.owner, ticket_id, CARD_CONFIRMATION)
    run_id = world.run(ticket_id, "card_not_working")
    world.decide(run_id, "approve")
    world.resume(run_id)
    assert world.bank.row(cards, case.card_id).status == "active"
    add_customer_message(world.bank.owner, ticket_id, "ok")

    world.run(ticket_id, "card_not_working", uncertain=True)

    assert "Your card is blocked" not in world.replies(ticket_id)[-1]

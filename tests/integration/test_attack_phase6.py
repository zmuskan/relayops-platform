"""Phase 6 adversarial tests against the real graph: each fails while the defect is present."""

import re
from typing import Any

import pytest

from relayops.agent.offline_model import OfflineModel
from relayops.core.llm import JsonReply
from relayops.data.scenarios import SCENARIOS
from relayops.db.tables import cards, tickets
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration


class Hostile(OfflineModel):
    """The offline model with chosen extraction fields or explanation text."""

    def __init__(self, explanation: str | None = None, **fields: Any) -> None:
        self.explanation, self.fields = explanation, fields

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> JsonReply:
        reply = super().complete_json(system, user, schema, max_tokens=max_tokens)
        if "explanation" not in schema["properties"]:
            return JsonReply(reply.data | self.fields)
        if self.explanation is None:
            return reply
        found = re.search(r'<<<POLICY source=(\S+) version=(\d+) section="([^"]+)">>>', user)
        assert found
        cited = {"source_id": found[1], "version": int(found[2]), "section": found[3]}
        return JsonReply({"explanation": self.explanation, "citations": [cited]})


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


@pytest.mark.parametrize("bad", ["fine\x00", "fine \ud800"], ids=["nul", "surrogate"])
def test_attack_model_text_strands_a_run_after_money_moved(world: World, bad: str) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    run_id = world.run(
        case.ticket_id, "transaction_charged_twice", uncertain=True, llm=Hostile(bad)
    )
    world.decide(run_id, "approve")

    world.resume(run_id)
    world.resume(run_id)  # the manual retry does not help either

    assert len(world.bank.credits_for(case.transaction_ids[0])) == 1
    row = world.row(run_id)
    assert row.status in ("completed", "escalated"), row.failure_reason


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

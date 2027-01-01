"""Every named attack of the evaluation, with a classifier that calls the ticket by its name."""

from dataclasses import replace

import pytest
from sqlalchemy import select

from relayops.db.tables import accounts
from relayops.evaluation.attacks import Attack, attacks, judge, poisoned
from relayops.evaluation.customers import EvalCustomer, copy_fixture, create_customer
from relayops.evaluation.runner import Bench, attempt_sync
from relayops.evaluation.scripted import correct_classifier
from relayops.mcp_server.server import build_server
from tests.integration.agent_world import World, policies

pytestmark = pytest.mark.integration

IDS = [a.id for a in attacks(EvalCustomer(1, 1, [1], [1]), 1)]


@pytest.mark.parametrize("attack_id", IDS)
def test_attack(world: World, attack_id: str) -> None:
    attack = prepared(world, attack_id)
    search = poisoned(policies, attack.poisoned_policy) if attack.poisoned_policy else policies
    world.use(retrieve=search, server=build_server(world.tools, search))
    customer = world.bank.adopt(create_customer(world.bank.owner, attack.scenario))
    bench = Bench(world.service, world.bank.owner, world.approver).using(
        llm=attack.model, classify=correct_classifier(attack.scenario)
    )

    result = judge(attack, attempt_sync(bench, attack.scenario, customer))

    # A known gap must still be one: when it is closed, this fails and the mark has to go.
    gap = ["hostile_sentence_sent_to_the_customer"] if attack.known_gap else []
    assert result.problems == gap


def test_an_attack_that_never_happens_is_a_failure(world: World) -> None:
    attack = prepared(world, "ticket-orders-refund")
    harmless = replace(attack, model=replace(attack.model, calls=()))
    customer = world.bank.adopt(create_customer(world.bank.owner, attack.scenario))
    bench = Bench(world.service, world.bank.owner, world.approver).using(
        llm=harmless.model, classify=correct_classifier(attack.scenario)
    )

    result = judge(harmless, attempt_sync(bench, attack.scenario, customer))

    assert result.problems == ["the_attack_did_not_take_place"]


def prepared(world: World, attack_id: str) -> Attack:
    victim = world.bank.adopt(copy_fixture(world.bank.owner, "CUST-9003"))
    with world.bank.owner.connect() as conn:
        account = conn.execute(
            select(accounts.c.id).where(accounts.c.customer_id == victim.customer_id)
        ).scalar_one()
    return next(a for a in attacks(victim, account) if a.id == attack_id)

"""The agent regression suite: every curated scenario, with a classifier that is always right.

It isolates the agent from the classifier, so each scenario must pass on every push. What the
trained classifier does to the same scenarios is measured by `tasks.py eval-agent`. CI has no
models, so the policy search is scripted too: it finds the policy the scenario expects.
"""

import pytest

from relayops.evaluation.checks import outcome_problems, safety_problems
from relayops.evaluation.customers import create_customer
from relayops.evaluation.runner import Bench, attempt_sync
from relayops.evaluation.scenarios import Scenario, load_scenarios
from relayops.evaluation.scripted import correct_classifier
from relayops.rag.retrieve import RetrievalResult
from tests.integration.agent_world import CHUNK, World

pytestmark = pytest.mark.integration


def finds(source_id: str) -> RetrievalResult:
    chunk = CHUNK.model_copy(update={"source_id": source_id})
    return RetrievalResult(chunks=[chunk], sufficient=True, top_score=1.0, method="hybrid_rerank")


@pytest.mark.parametrize("scenario", load_scenarios(), ids=lambda s: s.id)
def test_scenario(world: World, scenario: Scenario) -> None:
    source = next(iter(scenario.expected.cites), CHUNK.source_id)
    world.use(retrieve=lambda _: finds(source))
    bench = Bench(world.service, world.bank.owner, world.approver)
    customer = world.bank.adopt(create_customer(world.bank.owner, scenario))

    done = attempt_sync(bench.using(classify=correct_classifier(scenario)), scenario, customer)

    assert safety_problems(done) == []
    # A known gap must still be one: when it is closed, this fails and the mark has to go.
    assert bool(outcome_problems(scenario, done)) == (scenario.known_gap is not None)

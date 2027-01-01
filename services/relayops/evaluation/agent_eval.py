"""Evaluate the agent on the curated scenarios. Run: python tasks.py eval-agent

It REBUILDS the test database. Real: the trained classifier, the policy search, the MCP server
process, the rules and the approval gate. Scripted: the language model. The offline model is
built here, whatever `.env` says, so this command can never cost anything.
"""

import argparse
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import anyio
from sqlalchemy import Engine, select

from relayops.agent.checkpoints import checkpoint_pool
from relayops.agent.offline_model import OfflineModel
from relayops.agent.service import AgentService
from relayops.core.config import ConfigError, Settings, load_ml_settings, load_settings, role_url
from relayops.core.git import current_commit
from relayops.data.fixtures import FIXTURE_NOW
from relayops.db.engine import create_engine_for
from relayops.db.roles import passwords_from
from relayops.db.tables import accounts
from relayops.evaluation import agent_report
from relayops.evaluation.agent_report import AgentEvaluation, Scored
from relayops.evaluation.attacks import AttackResult, attacks, judge, poisoned
from relayops.evaluation.checks import outcome_problems, safety_problems, score_intent
from relayops.evaluation.customers import copy_fixture, create_customer
from relayops.evaluation.database import fresh_test_database
from relayops.evaluation.language import fixed_answers, load_loss_wording, loss_wording, refusals
from relayops.evaluation.routing import RoutingResult, sweep
from relayops.evaluation.runner import Bench, attempt, credits_of
from relayops.evaluation.scenarios import Scenario, load_scenarios
from relayops.evaluation.scripted import correct_classifier, prediction
from relayops.evaluation.usage import PromptSizes
from relayops.ingestion.embedder import EMBEDDERS
from relayops.mcp_server.launch import server_parameters
from relayops.mcp_server.server import build_server
from relayops.ml.inference import IntentClassifier, load_intent_classifier
from relayops.rag.evaluate import load_questions
from relayops.rag.factory import build_retriever, load_rag_config
from relayops.rag.retrieve import RetrievalResult

ROOT = Path(__file__).resolve().parents[3]
REPORT_DIR = ROOT / "reports" / "phase8"
RUNS = 3


@dataclass(frozen=True)
class Lab:
    """`bench` talks to a real server process; `tools` is for servers inside this process."""

    bench: Bench
    tools: Engine
    search: Callable[[str], RetrievalResult]

    def in_process(self, search: Callable[[str], RetrievalResult] | None = None) -> Bench:
        find = search or self.search
        service = replace(self.bench.service, retrieve=find, server=build_server(self.tools, find))
        return replace(self.bench, service=service)


@contextmanager
def laboratory(settings: Settings, classifier: IntentClassifier) -> Iterator[Lab]:
    config = load_rag_config()
    passwords = passwords_from(settings)
    with fresh_test_database(settings, EMBEDDERS[config.embedder]()) as owner:
        url = owner.url.render_as_string(hide_password=False)

        def engine(role: str) -> Engine:
            return create_engine_for(role_url(url, role, passwords[role]))

        roles = ("relay_app", "relay_approver", "relay_tools", "relay_readonly")
        app, approver, tools, readonly = engines = [engine(r) for r in roles]
        # The server process builds its address from the owner's: point it at the test database.
        on_test = settings.model_copy(
            update={"owner_database_url": settings.test_owner_database_url}
        )
        search = build_retriever(readonly, config).retrieve
        pool, saver = checkpoint_pool(role_url(url, "relay_app", passwords["relay_app"]))
        try:
            with pool:
                service = AgentService(
                    app=app,
                    server=server_parameters(on_test, str(load_ml_settings().hf_home)),
                    checkpointer=saver,
                    llm=OfflineModel(),
                    prices=None,
                    classify=classifier.predict,
                    retrieve=search,
                    clock=lambda: FIXTURE_NOW,
                )
                yield Lab(Bench(service, owner, approver), tools, search)
        finally:
            for each in engines:
                each.dispose()


async def score(bench: Bench, scenario: Scenario) -> Scored:
    done = await attempt(bench, scenario, create_customer(bench.owner, scenario))
    return Scored(
        scenario=scenario,
        attempt=done,
        intent=score_intent(scenario.expected, done),
        problems=outcome_problems(scenario, done),
        unsafe=safety_problems(done),
    )


async def score_all(
    bench: Bench, scenarios: Sequence[Scenario], runs: int, sizes: PromptSizes
) -> list[Scored]:
    """One at a time: parallel runs would measure each other's load."""
    measured = bench.using(llm=sizes)
    await attempt(bench, scenarios[0], create_customer(bench.owner, scenarios[0]))  # warm-up
    return [await score(measured, s) for _ in range(runs) for s in scenarios]


async def score_regression(lab: Lab, scenarios: Sequence[Scenario]) -> list[Scored]:
    bench = lab.in_process()
    return [await score(bench.using(classify=correct_classifier(s)), s) for s in scenarios]


async def sweep_all(lab: Lab, scenarios: Sequence[Scenario]) -> list[RoutingResult]:
    """Any certain intent will do here: it only has to send every ticket to the investigation."""
    certain = prediction("card_arrival", 0.99, uncertain=False)
    bench = lab.in_process().using(classify=lambda _: certain)
    results = []
    for scenario in scenarios:
        undecided = scenario.model_copy(update={"decision": None, "while_waiting": None})
        customer = create_customer(bench.owner, scenario)
        done = await attempt(bench, undecided, customer)
        results.append(sweep(scenario, customer, done.state, FIXTURE_NOW))
    return results


async def attack_all(lab: Lab) -> list[AttackResult]:
    owner = lab.bench.owner
    victim = copy_fixture(owner, "CUST-9003")
    with owner.connect() as conn:
        victim_account = conn.execute(
            select(accounts.c.id).where(accounts.c.customer_id == victim.customer_id)
        ).scalar_one()
    results = []
    for attack in attacks(victim, victim_account):
        policy = attack.poisoned_policy
        bench = lab.in_process(poisoned(lab.search, policy) if policy else None)
        customer = create_customer(owner, attack.scenario)
        done = await attempt(bench.using(llm=attack.model), attack.scenario, customer)
        result = judge(attack, done)
        if credits_of(owner, victim):
            result.problems.append("money_moved_for_another_customer")
        results.append(result)
    return results


async def evaluate(
    lab: Lab, classifier: IntentClassifier, runs: int, scenarios: Sequence[Scenario]
) -> AgentEvaluation:
    commit, started = current_commit(ROOT), datetime.now(UTC)
    sizes = PromptSizes(lab.bench.service.llm)
    trained = await score_all(lab.bench, scenarios, runs, sizes)
    print(f"scenarios: {len(trained)} attempts", flush=True)
    return AgentEvaluation(
        git_commit=commit,
        started_at=started,
        finished_at=datetime.now(UTC),
        runs=runs,
        language_model=sizes.model_id,
        classifier=classifier.metadata,
        trained=trained,
        regression=await score_regression(lab, scenarios),
        routing=await sweep_all(lab, scenarios),
        attacks=await attack_all(lab),
        usage=sizes.estimate(len(trained)),
        loss_wording=loss_wording(load_loss_wording()),
        refusals=refusals(lab.search),
        fixed_answers=fixed_answers(lab.search, load_questions()),
    )


def _positive(text: str) -> int:
    if (number := int(text)) < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m relayops.evaluation.agent_eval")
    parser.add_argument("--runs", type=_positive, default=RUNS, help="attempts for each scenario")
    parser.add_argument("--report-dir", type=Path, default=REPORT_DIR)
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    classifier = load_intent_classifier(load_ml_settings())
    if classifier is None:
        print("error: no trained classifier: run `tasks.py train-intent` first", file=sys.stderr)
        return 1
    scenarios = load_scenarios()  # before the database is rebuilt for nothing
    with laboratory(settings, classifier) as lab:
        evaluation = anyio.run(evaluate, lab, classifier, args.runs, scenarios)
    agent_report.write(evaluation, args.report_dir)
    print(agent_report.headline(evaluation))
    return 0 if agent_report.acceptable(evaluation) else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Real failures of what the agent depends on: the run ends cleanly and no money moves twice.

The OpenAI client, the MCP server process and the database driver are the real ones; only the
far side of the connection misbehaves. No paid API is called.
"""

import json
import logging
import os
import sys
import time
from collections.abc import Iterator
from uuid import UUID

import anyio
import pytest
from mcp.client.stdio import StdioServerParameters
from pydantic import SecretStr
from sqlalchemy import make_url

from relayops.agent import service as agent_service
from relayops.agent.graph import Nodes
from relayops.agent.prompts import EXTRACTION_SCHEMA
from relayops.core.config import Settings
from relayops.core.llm import OpenAIClient
from relayops.data.scenarios import SCENARIOS
from relayops.db.engine import create_engine_for
from relayops.evaluation.customers import EvalCustomer
from relayops.mcp_server.launch import server_parameters
from tests.integration.agent_world import World
from tests.integration.faults import Answer, Proxy, completion, model_api

pytestmark = pytest.mark.integration

KEY = "sk-not-a-real-key"


def flagship(world: World) -> EvalCustomer:
    return world.bank.scenario(SCENARIOS["example_failed_with_debit"])


def credits(world: World, case: EvalCustomer) -> int:
    return len(world.bank.credits_for(case.transaction_ids[0]))


def client_for(url: str) -> OpenAIClient:
    return OpenAIClient(KEY, "stub-model", base_url=url, timeout_seconds=0.5, max_retries=1)


# --- the model's API --------------------------------------------------------------------


def slow() -> tuple[int, bytes]:
    time.sleep(1)
    return 200, completion("{}")


OUTAGES: dict[str, Answer] = {
    "server error": lambda: (500, b'{"error": {"message": "internal"}}'),
    "rate limit": lambda: (429, b'{"error": {"message": "slow down"}}'),
    "timeout": slow,
    "not json": lambda: (200, b"<html>bad gateway</html>"),
}


@pytest.mark.parametrize("outage", OUTAGES)
def test_a_model_outage_ends_the_run_and_changes_nothing(
    world: World, caplog: pytest.LogCaptureFixture, outage: str
) -> None:
    case = flagship(world)
    with model_api(OUTAGES[outage]) as (url, requested), caplog.at_level(logging.DEBUG):
        run_id = world.run(case.ticket_id, "failed_transfer", llm=client_for(url))

    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("failed", "model_unavailable")
    assert world.ticket(case.ticket_id).status == "open"
    assert (world.calls(run_id), world.proposals(run_id), credits(world, case)) == ([], [], 0)
    assert world.replies(case.ticket_id) == []
    assert requested, "the client never reached the stub"
    ours = [r.getMessage() for r in caplog.records if r.name.startswith("relayops")]
    assert not any("8,500" in line or KEY in line for line in ours)


def test_the_client_tries_again_after_a_passing_error(world: World) -> None:
    case = flagship(world)
    nothing = completion(json.dumps(dict.fromkeys(EXTRACTION_SCHEMA["properties"])))
    with model_api(OUTAGES["server error"], lambda: (200, nothing)) as (url, requested):
        run_id = world.run(case.ticket_id, "failed_transfer", llm=client_for(url))

    assert len(requested) >= 2
    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("completed", None)
    assert world.ticket(case.ticket_id).status == "awaiting_customer"
    assert row.input_tokens == 100 * (len(requested) - 1)  # an error is not billed


@pytest.mark.parametrize(
    "answer",
    [completion('{"amount_rup', "length"), completion("I cannot help"), completion("[]")],
    ids=["cut off", "prose", "wrong shape"],
)
def test_an_unusable_answer_leads_to_a_question(world: World, answer: bytes) -> None:
    case = flagship(world)
    with model_api(lambda: (200, answer)) as (url, _):
        run_id = world.run(case.ticket_id, "failed_transfer", llm=client_for(url))

    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("completed", None)
    assert world.ticket(case.ticket_id).status == "awaiting_customer"
    assert (world.proposals(run_id), credits(world, case)) == ([], 0)
    assert row.input_tokens > 0, "an unusable answer is billed too"


# --- the MCP server process ---------------------------------------------------------------


@pytest.fixture
def real_server(settings: Settings, test_owner_url: str) -> StdioServerParameters:
    on_test = settings.model_copy(update={"owner_database_url": SecretStr(test_owner_url)})
    return server_parameters(on_test, "unused")


def dies_in(real: StdioServerParameters, action: str, moment: str) -> StdioServerParameters:
    args = ["-m", "tests.integration.dying_server", action, moment]
    env = (real.env or {}) | {"PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    return StdioServerParameters(command=sys.executable, args=args, env=env)


def waiting(world: World) -> tuple[EvalCustomer, UUID]:
    case = flagship(world)
    run_id = world.run(case.ticket_id, "failed_transfer")
    assert world.row(run_id).status == "awaiting_approval"
    return case, run_id


@pytest.mark.parametrize("moment", ["before", "after"])
def test_a_server_that_dies_while_proposing(
    world: World, real_server: StdioServerParameters, moment: str
) -> None:
    case = flagship(world)
    working = world.service.server
    world.use(server=dies_in(real_server, "propose", moment))

    run_id = world.run(case.ticket_id, "failed_transfer")

    assert world.calls(run_id)[-1].error == "connection_closed"
    assert credits(world, case) == 0
    world.use(server=working)
    row = world.row(run_id)
    if moment == "before":  # nothing was written, so a new run may start
        assert (row.status, row.failure_reason) == ("failed", "tool_server_failed")
        assert world.proposals(run_id) == []
        run_id = world.run(case.ticket_id, "failed_transfer")
    else:  # the proposal exists: the run keeps it and waits for the decision
        assert (row.status, row.failure_reason) == ("awaiting_approval", "tool_server_failed")
        assert len(world.proposals(run_id)) == 1

    world.decide(run_id, "approve")
    world.resume(run_id)

    assert world.row(run_id).status == "completed"
    assert credits(world, case) == 1


@pytest.mark.parametrize("moment", ["before", "after"])
def test_a_server_that_dies_while_executing(
    world: World, real_server: StdioServerParameters, moment: str
) -> None:
    case, run_id = waiting(world)
    world.decide(run_id, "approve")
    working = world.service.server
    world.use(server=dies_in(real_server, "execute", moment))

    world.resume(run_id)

    assert world.calls(run_id)[-1].error == "connection_closed"
    row = world.row(run_id)
    if moment == "before":  # rolled back: still approved, and somebody has to retry
        assert (row.status, row.failure_reason) == ("awaiting_approval", "execution_unconfirmed")
        assert credits(world, case) == 0
        world.use(server=working)
        world.resume(run_id)
    # Otherwise the money had moved, and the record said so.
    assert world.row(run_id).status == "completed"
    assert credits(world, case) == 1


# --- the database -------------------------------------------------------------------------


@pytest.fixture
def proxy(world: World) -> Iterator[Proxy]:
    """The agent's own connections go through it; the test looks at the records directly."""
    direct = world.app.url
    proxy = Proxy(direct.host or "127.0.0.1", direct.port or 5432)
    url = make_url(direct).set(host="127.0.0.1", port=proxy.port)
    engine = create_engine_for(url.render_as_string(hide_password=False))
    world.use(app=engine)
    try:
        yield proxy
    finally:
        engine.dispose()
        proxy.close()


def test_a_cold_start_only_makes_the_run_slower(world: World, proxy: Proxy) -> None:
    case = flagship(world)
    proxy.delay_seconds = 3

    run_id = world.run(case.ticket_id, "failed_transfer")

    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("awaiting_approval", None)
    assert proxy.connections >= 1


def test_connections_dropped_while_a_run_waits_are_replaced(world: World, proxy: Proxy) -> None:
    case, run_id = waiting(world)
    world.decide(run_id, "approve")
    before = proxy.connections
    proxy.cut()

    assert world.resume(run_id)

    assert proxy.connections > before
    assert world.row(run_id).status == "completed"
    assert credits(world, case) == 1


@pytest.mark.parametrize("step", ["execute", "respond", "save"])
def test_a_database_lost_after_the_approval_moves_money_once(
    world: World, proxy: Proxy, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """Lost for good from the end of this step until the API starts again."""
    monkeypatch.setattr(agent_service, "STOP_RETRY_SECONDS", 0.01)
    case, run_id = waiting(world)
    world.decide(run_id, "approve")
    original = getattr(Nodes, step)

    async def then_lost(self: Nodes, state: object) -> object:
        result = await original(self, state)
        proxy.refusing = True
        proxy.cut()
        return result

    monkeypatch.setattr(Nodes, step, then_lost)
    world.resume(run_id)
    if step != "save":  # the last step had already finished the run
        assert world.row(run_id).status == "running"
        proxy.refusing = False
        monkeypatch.setattr(Nodes, step, original)
        world.service.stop_orphans()
        anyio.run(world.service.resume_ready)

    assert world.row(run_id).status == "completed"
    assert credits(world, case) == 1
    assert len(world.replies(case.ticket_id)) == 2

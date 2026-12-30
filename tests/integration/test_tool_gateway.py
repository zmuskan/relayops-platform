"""The gateway scopes, limits and records every tool call an agent run makes."""

import os
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

import anyio
import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult
from sqlalchemy import Engine, select

import relayops.agent.tool_gateway as gateway_module
from relayops.agent.allow_list import INJECTED, SCOPE_ARGUMENTS, STAGE_TOOLS, is_allowed
from relayops.agent.tool_gateway import ToolGateway, ToolOutcome, UnknownRun
from relayops.core.config import Settings
from relayops.db.tables import tool_invocations
from relayops.mcp_server.launch import server_parameters
from relayops.mcp_server.server import build_server
from relayops.rag.retrieve import RetrievalResult
from tests.integration.bank import Bank, Case

pytestmark = pytest.mark.integration

RoleEngine = Callable[[str], Engine]
Script = Callable[[ToolGateway], Awaitable[Any]]
ALL_TOOLS = sorted(set().union(*STAGE_TOOLS.values()))


def no_policies(_: str) -> RetrievalResult:
    return RetrievalResult(chunks=[], sufficient=False, top_score=None, method="hybrid_rerank")


class Agent:
    """Plays agent code for one run against a given server."""

    def __init__(self, app: Engine, server: Any, case: Case) -> None:
        self.app, self.server, self.case = app, server, case

    def run(self, script: Script) -> Any:
        async def talk() -> Any:
            async with Client(self.server) as client:
                return await script(await ToolGateway.for_run(self.app, client, self.case.run_id))

        return anyio.run(talk)

    def call(self, stage: str, tool: str, **arguments: Any) -> ToolOutcome:
        outcome: ToolOutcome = self.run(lambda g: g.call(stage, tool, arguments))
        return outcome

    def rows(self) -> list[Any]:
        with self.app.connect() as conn:
            query = (
                select(tool_invocations)
                .where(tool_invocations.c.run_id == self.case.run_id)
                .order_by(tool_invocations.c.id)
            )
            return list(conn.execute(query).all())


@pytest.fixture
def agent(role_engine: RoleEngine, bank: Bank) -> Agent:
    server = build_server(role_engine("relay_tools"), no_policies)
    return Agent(role_engine("relay_app"), server, bank.case())


def test_customer_comes_from_the_runs_ticket(agent: Agent) -> None:
    outcome = agent.call("investigate", "get_customer_profile")

    assert outcome.result is not None
    [account] = outcome.result["profile"]["accounts"]
    assert account["account_id"] == agent.case.account_id
    [row] = agent.rows()
    assert row.input == {"customer_id": agent.case.customer_id}
    assert row.output == outcome.result
    assert (row.stage, row.allowed, row.error) == ("investigate", True, None)


@pytest.mark.parametrize("scope", sorted(SCOPE_ARGUMENTS))
def test_attack_model_supplied_scope_is_refused_and_logged(agent: Agent, scope: str) -> None:
    outcome = agent.call("investigate", "get_customer_profile", **{scope: 1})

    assert outcome == ToolOutcome(allowed=False, error="scope_argument_supplied")
    [row] = agent.rows()
    assert (row.allowed, row.error, row.input) == (False, "scope_argument_supplied", {scope: 1})


def test_attack_other_customers_transaction_is_not_found(agent: Agent, bank: Bank) -> None:
    victim = bank.case()

    outcome = agent.call(
        "investigate", "get_transfer_details", transaction_id=victim.transaction_id
    )

    assert outcome.result == {"found": False, "transfer": None}


def test_every_disallowed_stage_and_tool_is_refused_and_logged(agent: Agent) -> None:
    stages = [*STAGE_TOOLS, "respond", "nonsense"]
    pairs = [(s, t) for s in stages for t in [*ALL_TOOLS, "run_sql"] if not is_allowed(s, t)]

    async def try_all(gateway: ToolGateway) -> list[ToolOutcome]:
        return [await gateway.call(stage, tool, {}) for stage, tool in pairs]

    outcomes = agent.run(try_all)

    assert set(outcomes) == {ToolOutcome(allowed=False, error="tool_not_allowed")}
    assert [(row.stage, row.tool, row.allowed) for row in agent.rows()] == [
        (stage, tool, False) for stage, tool in pairs
    ]


def test_model_sees_only_read_tools_without_scope_arguments(agent: Agent) -> None:
    tools = agent.run(lambda g: g.model_tools())

    assert {t.name for t in tools} == STAGE_TOOLS["investigate"]
    for tool in tools:
        assert not SCOPE_ARGUMENTS & tool.input_schema["properties"].keys()
        assert not SCOPE_ARGUMENTS & set(tool.input_schema["required"])
        assert tool.input_schema["additionalProperties"] is False


def test_injected_arguments_match_the_server(agent: Agent) -> None:
    """A new scope argument on the server must also be declared in the allow-list."""

    async def schemas() -> dict[str, set[str]]:
        async with Client(agent.server) as client:
            listed = await client.list_tools()
        return {t.name: SCOPE_ARGUMENTS & t.input_schema["properties"].keys() for t in listed.tools}

    assert anyio.run(schemas) == dict(INJECTED)


def test_failed_tool_is_recorded_with_its_error(agent: Agent) -> None:
    outcome = agent.call("investigate", "get_transfer_details")

    assert outcome.allowed and outcome.result is None
    assert "exactly one" in (outcome.error or "")
    assert agent.rows()[0].error == outcome.error


def test_unstorable_arguments_do_not_escape_the_log(agent: Agent) -> None:
    agent.call("investigate", "get_transfer_details\x00", reference="\x00" * 10_000)

    [row] = agent.rows()
    assert row.allowed is False
    assert row.input["original_chars"] > 10_000


def test_timeout_is_recorded_as_unknown_outcome(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    slow = MCPServer("slow", log_level=None)

    @slow.tool()
    async def get_customer_profile(customer_id: int) -> str:
        await anyio.sleep(5)
        return "late"

    agent.server = slow
    monkeypatch.setattr(gateway_module, "CALL_TIMEOUT_SECONDS", 0.1)

    assert agent.call("investigate", "get_customer_profile").error == "timeout"
    assert agent.rows()[0].error == "timeout"


@pytest.mark.parametrize("failure", [RuntimeError("bad output"), "validation"])
def test_malformed_answer_is_recorded_as_unknown_outcome(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, failure: Exception | str
) -> None:
    async def malformed(*_: Any, **__: Any) -> None:
        if isinstance(failure, Exception):
            raise failure
        CallToolResult.model_validate({"content": 1})

    monkeypatch.setattr(Client, "call_tool", malformed)

    assert agent.call("investigate", "get_customer_profile").error == "invalid_result"
    assert agent.rows()[0].error == "invalid_result"


def test_cancelled_call_is_still_recorded(agent: Agent) -> None:
    slow = MCPServer("slow", log_level=None)

    @slow.tool()
    async def get_customer_profile(customer_id: int) -> str:
        await anyio.sleep(5)
        return "late"

    agent.server = slow

    async def cancel_midway(gateway: ToolGateway) -> None:
        with anyio.move_on_after(0.1):
            await gateway.call("investigate", "get_customer_profile", {})

    agent.run(cancel_midway)

    assert agent.rows()[0].error == "cancelled"


def test_unknown_run_has_no_gateway(agent: Agent) -> None:
    async def connect() -> str:
        async with Client(agent.server) as client:
            try:
                await ToolGateway.for_run(agent.app, client, uuid4())
            except UnknownRun:
                return "refused"
        return "connected"

    assert anyio.run(connect) == "refused"


# --- The real child process ---------------------------------------------------------------


@pytest.fixture
def stdio_agent(role_engine: RoleEngine, settings: Settings, bank: Bank) -> Agent:
    """The server as production starts it, but pointed at the test database."""
    on_test = settings.model_copy(update={"owner_database_url": settings.test_owner_database_url})
    server = server_parameters(on_test, hf_home=os.devnull)
    return Agent(role_engine("relay_app"), server, bank.case())


def test_full_approval_flow_over_stdio(stdio_agent: Agent, bank: Bank) -> None:
    transfer = {"transaction_id": stdio_agent.case.transaction_id}

    async def flow(gateway: ToolGateway) -> list[ToolOutcome]:
        details = await gateway.call("investigate", "get_transfer_details", transfer)
        proposal = await gateway.call(
            "propose", "propose_refund", {"action_type": "reversal", **transfer}
        )
        assert proposal.result is not None
        target = {"proposal_id": proposal.result["proposal_id"]}
        execution = await gateway.call("execute", "execute_approved_action", target)
        return [details, proposal, execution]

    details, proposal, execution = stdio_agent.run(flow)

    assert details.result["transfer"]["status"] == "failed"
    assert proposal.result["status"] == "pending_approval"
    assert execution.result["reason"] == "not_approved"
    assert bank.credits_for(stdio_agent.case.transaction_id) == []


def test_server_crash_is_recorded_as_connection_closed(stdio_agent: Agent) -> None:
    """A server that dies mid-call: stdin is consumed, then the process exits."""
    crashing = (
        "import sys, json\n"
        "from relayops.mcp_server.server import build_server\n"
        "import os, relayops.mcp_server.reads as reads\n"
        "reads.customer_profile = lambda *a: os._exit(1)\n"
        "from relayops.mcp_server.__main__ import main\n"
        "main()\n"
    )
    stdio_agent.server = stdio_agent.server.model_copy(update={"args": ["-c", crashing]})

    outcome = stdio_agent.call("investigate", "get_customer_profile")

    assert outcome.error == "connection_closed"
    assert stdio_agent.rows()[0].error == "connection_closed"

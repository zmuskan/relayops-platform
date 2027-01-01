"""Drives runs: connects the MCP server, runs the graph, pauses and resumes it.

Each drive starts its own MCP server process, so one crash cannot reach another run.
No exception leaves `drive` or `resume`: these run in the background, and the run's row is
where a failure is reported.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import anyio
import anyio.to_thread
import psycopg
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.server.mcpserver import MCPServer
from mcp.shared.exceptions import MCPError
from psycopg_pool import PoolTimeout
from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError

from relayops.agent import facts, runs
from relayops.agent.graph import (
    AgentDeps,
    ClassifierUnavailable,
    ExecutionUnconfirmed,
    Graph,
    ToolFailure,
    build_graph,
)
from relayops.agent.metering import MeteredLLM, Prices
from relayops.agent.policies import PolicyOutdated
from relayops.agent.state import Approval, RunState
from relayops.agent.tool_gateway import ToolGateway
from relayops.core.llm import LLMClient, LLMError, Usage
from relayops.db.approvals import expire_proposals
from relayops.db.tables import agent_runs, tickets
from relayops.ml.inference import Prediction
from relayops.rag.retrieve import RetrievalError, RetrievalResult

logger = logging.getLogger(__name__)

STOP_ATTEMPTS = 3
STOP_RETRY_SECONDS = 1.0
MCP_TIMEOUT_SECONDS = 60.0  # for connecting and listing; the gateway sets one for each call


class NoCheckpoint(Exception):
    """Nothing was saved for this run, so there is nothing to continue."""


# First match wins. The codes are all a caller ever sees: exception text can hold data.
FAILURES: tuple[tuple[type[BaseException] | tuple[type[BaseException], ...], str], ...] = (
    (LLMError, "model_unavailable"),
    (ClassifierUnavailable, "classifier_unavailable"),
    (ExecutionUnconfirmed, "execution_unconfirmed"),
    (PolicyOutdated, "policy_outdated"),
    (NoCheckpoint, "checkpoint_missing"),
    ((SQLAlchemyError, psycopg.Error, PoolTimeout), "database_unavailable"),
    ((ToolFailure, MCPError), "tool_server_failed"),
    ((RetrievalError, OSError), "retrieval_unavailable"),
)


def failure_code(exc: BaseException) -> str:
    return next((code for kinds, code in FAILURES if isinstance(exc, kinds)), "internal_error")


@dataclass(frozen=True)
class AgentService:
    app: Engine  # logs in as relay_app
    server: StdioServerParameters | MCPServer
    checkpointer: BaseCheckpointSaver[str]
    llm: LLMClient
    prices: Prices | None
    classify: Callable[[str], Prediction] | None
    retrieve: Callable[[str], RetrievalResult]
    clock: Callable[[], datetime]

    def start(self, ticket_id: int) -> UUID:
        """Create the run's row. Call `drive` next. Raises TicketNotFound or RunActive."""
        return runs.start(self.app, ticket_id, self.llm.model_id)

    async def drive(self, run_id: UUID) -> None:
        """Work on a new run until it finishes, waits for approval, or breaks off."""
        await self._guarded(run_id, None)

    async def resume(self, run_id: UUID) -> bool:
        """Continue a waiting run if its proposal was decided. False if there is nothing to do."""
        try:
            approval = await anyio.to_thread.run_sync(runs.claim, self.app, run_id)
        except SQLAlchemyError as exc:  # the run still waits, so it can be resumed later
            logger.error("run %s: cannot resume (%s)", run_id, type(exc).__name__)
            return False
        if approval is None:
            return False
        await self._guarded(run_id, approval)
        return True

    def expire_overdue(self) -> None:
        expire_proposals(self.app)

    async def resume_proposal(self, proposal_id: int) -> None:
        """Continue every run that waits on this proposal, not only the one that made it."""
        for run_id in await anyio.to_thread.run_sync(runs.waiting_on, self.app, proposal_id):
            await self.resume(run_id)

    def stop_orphans(self) -> None:
        """Settle the runs the last process left behind. Only before this one starts any."""
        runs.stop_orphans(self.app)

    async def resume_ready(self) -> None:
        """Continue every waiting run whose proposal was decided or has expired.

        Must not raise: it runs next to the API, and an error would take the API down.
        """
        try:
            ready = await anyio.to_thread.run_sync(runs.ready_to_resume, self.app)
        except SQLAlchemyError as exc:
            logger.error("cannot look for runs to resume (%s)", type(exc).__name__)
            return
        for run_id in ready:
            await self.resume(run_id)

    async def _guarded(self, run_id: UUID, approval: Approval | None) -> None:
        failure: Exception | None = None
        connected = False
        try:
            async with Client(self.server, read_timeout_seconds=MCP_TIMEOUT_SECONDS) as client:
                connected = True
                try:
                    await self._work(client, run_id, approval)
                except Exception as exc:  # inside, so the client cannot wrap it in a group
                    failure = exc
        except Exception as exc:
            if connected:  # the work is over either way; only the goodbye failed
                logger.warning("run %s: MCP client closed with %s", run_id, type(exc).__name__)
            else:
                failure = ToolFailure("the MCP server did not start")
        if failure is not None:
            await self._stop(run_id, failure)

    async def _stop(self, run_id: UUID, failure: Exception) -> None:
        code = failure_code(failure)
        # Only unexpected errors get a traceback: database errors can quote customer data.
        logger.error(
            "run %s stopped: %s (%s)",
            run_id,
            code,
            type(failure).__name__,
            exc_info=failure if code == "internal_error" else None,
        )
        for attempt in range(1, STOP_ATTEMPTS + 1):
            try:
                await anyio.to_thread.run_sync(runs.stop, self.app, run_id, code)
                return
            except SQLAlchemyError as exc:
                logger.error("run %s: cannot record the stop (%s)", run_id, type(exc).__name__)
                if attempt < STOP_ATTEMPTS:
                    await anyio.sleep(STOP_RETRY_SECONDS)
        # Still unrecorded: the row stays `running` until the next start of the API cleans up.

    async def _work(self, client: Client, run_id: UUID, approval: Approval | None) -> None:
        deps = AgentDeps(
            app=self.app,
            gateway=await ToolGateway.for_run(self.app, client, run_id),
            llm=MeteredLLM(self.llm, lambda usage: self._count(run_id, usage)),
            classify=self.classify,
            retrieve=self.retrieve,
            clock=self.clock,
        )
        graph = build_graph(deps, self.checkpointer)
        config: RunnableConfig = {"configurable": {"thread_id": str(run_id)}}
        step: Any
        if approval is None:
            step = await anyio.to_thread.run_sync(self._initial_state, run_id)
        else:
            step = await _next_input(graph, config, approval)
        while True:
            # sync: a step's result is stored before the next step can act on it.
            result = await graph.ainvoke(step, config, durability="sync")
            if "__interrupt__" not in result:
                return
            await anyio.to_thread.run_sync(runs.pause, self.app, run_id)
            # The decision may have come in before the pause was recorded.
            decided = await anyio.to_thread.run_sync(runs.claim, self.app, run_id)
            if decided is None:
                return
            step = Command(resume=decided)

    def _count(self, run_id: UUID, usage: Usage) -> None:
        cost = self.prices.cost_usd_micros(usage) if self.prices else None
        runs.add_usage(self.app, run_id, usage, cost)

    def _initial_state(self, run_id: UUID) -> RunState:
        with self.app.connect() as conn:
            ticket = conn.execute(
                select(tickets)
                .join(agent_runs, agent_runs.c.ticket_id == tickets.c.id)
                .where(agent_runs.c.id == run_id)
            ).one()
            return {
                "run_id": run_id,
                "ticket_id": ticket.id,
                "subject": ticket.subject,
                "opened_at": ticket.opened_at,
                "messages": facts.ticket_messages_of(conn, ticket.id),
            }


async def _next_input(graph: Graph, config: RunnableConfig, approval: Approval) -> Any:
    """How to continue depends on where the saved run stands.

    `Command(resume=...)` is right only at the pause. Anywhere else LangGraph would drop the
    value, and for an unknown run it would silently start a new one.
    """
    saved = await graph.aget_state(config)
    if not saved.next:
        raise NoCheckpoint("no unfinished checkpoint for this run")
    return Command(resume=approval) if saved.interrupts else None

"""Runs the agent in a test: real graph, MCP server and database; fake model and classifier."""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import anyio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from relayops.agent.checkpoints import ThreadedPostgresSaver
from relayops.agent.offline_model import OfflineModel
from relayops.agent.service import AgentService
from relayops.api.app import create_app
from relayops.api.cases import case_routes
from relayops.api.console import console_routes
from relayops.api.evaluations import evaluation_routes
from relayops.api.operations import operations_routes
from relayops.api.proposals import proposal_routes
from relayops.core.llm import LLMClient
from relayops.data.fixtures import FIXTURE_NOW
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.db.approvals import DecisionOutcome, record_decision
from relayops.db.tables import (
    action_proposals,
    agent_runs,
    escalations,
    ticket_messages,
    tickets,
    tool_invocations,
)
from relayops.ingestion.chunking import chunk_document
from relayops.ingestion.documents import load_documents
from relayops.mcp_server.server import build_server
from relayops.ml.inference import Prediction
from relayops.rag.retrieve import RetrievalResult, RetrievedChunk
from tests.integration.bank import Bank

RoleEngine = Callable[[str], Engine]

SOURCES = Path(__file__).resolve().parents[2] / "knowledge" / "source_documents"


def current_sections(source_id: str) -> list[RetrievedChunk]:
    """The real sections of the policy in force, in the document's order."""
    [document] = [
        d
        for d in load_documents(SOURCES)
        if d.source_id == source_id and d.superseded_by_version is None
    ]
    return [
        RetrievedChunk(
            chunk_id=f"{source_id}-{n}",
            source_id=c.source_id,
            version=c.version,
            section=c.section,
            content=c.content,
            score=1.0,
            rank=n,
        )
        for n, c in enumerate(chunk_document(document), start=1)
    ]


CHUNK = current_sections("POL-SLA")[0]


def policies(_: str) -> RetrievalResult:
    return RetrievalResult(chunks=[CHUNK], sufficient=True, top_score=1.0, method="hybrid_rerank")


def says(intent: str, *, uncertain: bool = False) -> Callable[[str], Prediction]:
    """A classifier that always gives this answer."""
    confidence = 0.3 if uncertain else 0.95
    prediction = Prediction(
        intent, INTENT_WORKFLOWS[intent], confidence, [(intent, confidence)], uncertain
    )
    return lambda _: prediction


class World:
    """One test's agent and everything around it."""

    def __init__(self, roles: RoleEngine, bank: Bank, saver: ThreadedPostgresSaver) -> None:
        self.bank = bank
        self.app, self.approver = roles("relay_app"), roles("relay_approver")
        self.tools = roles("relay_tools")
        self.service = AgentService(
            app=self.app,
            server=build_server(self.tools, policies),
            checkpointer=saver,
            llm=OfflineModel(),
            prices=None,
            classify=says("failed_transfer"),
            retrieve=policies,
            clock=lambda: FIXTURE_NOW,
        )

    def application(self, *, with_agent: bool = True) -> FastAPI:
        """The HTTP API over this world. Without an agent only reading works."""
        agent = self.service if with_agent else None
        return create_app(
            lambda: None,
            None,
            case_routes(self.app, self.approver, agent),
            proposal_routes(self.app),
            console_routes(
                self.app,
                lambda: FIXTURE_NOW,
                clock_fixed=True,
                model_id=agent.llm.model_id if agent else None,
                classifier_loaded=with_agent,
            ),
            operations_routes(self.app),
            evaluation_routes(),
        )

    def api(self, *, with_agent: bool = True, raise_server_exceptions: bool = True) -> TestClient:
        return TestClient(
            self.application(with_agent=with_agent),
            base_url="http://localhost",
            raise_server_exceptions=raise_server_exceptions,
        )

    def use(self, **changes: Any) -> None:
        self.service = replace(self.service, **changes)

    def run(
        self,
        ticket_id: int,
        intent: str | None = None,
        *,
        uncertain: bool = False,
        llm: LLMClient | None = None,
        now: datetime | None = None,
    ) -> UUID:
        """Start a run and work on it until it ends or waits."""
        if intent is not None:
            self.use(classify=says(intent, uncertain=uncertain))
        if llm is not None:
            self.use(llm=llm)
        if now is not None:
            self.use(clock=lambda: now)
        run_id = self.service.start(ticket_id)
        anyio.run(self.service.drive, run_id)
        return run_id

    def resume(self, run_id: UUID) -> bool:
        return anyio.run(self.service.resume, run_id)

    def decide(self, run_id: UUID, decision: Any, role: str = "supervisor") -> DecisionOutcome:
        proposal_id = self.row(run_id).awaiting_proposal_id
        return record_decision(
            self.approver, proposal_id, self.bank.staff_id(role), decision, "test"
        )

    def _all(self, table: Any, condition: Any) -> list[Any]:
        with self.bank.owner.connect() as conn:
            return list(conn.execute(select(table).where(condition).order_by(table.c.id)).all())

    def row(self, run_id: UUID) -> Any:
        return self._all(agent_runs, agent_runs.c.id == run_id)[0]

    def ticket(self, ticket_id: int) -> Any:
        return self._all(tickets, tickets.c.id == ticket_id)[0]

    def proposals(self, run_id: UUID) -> list[Any]:
        return self._all(action_proposals, action_proposals.c.run_id == run_id)

    def calls(self, run_id: UUID) -> list[Any]:
        return self._all(tool_invocations, tool_invocations.c.run_id == run_id)

    def reasons(self, run_id: UUID) -> list[str]:
        return [e.reason for e in self._all(escalations, escalations.c.run_id == run_id)]

    def replies(self, ticket_id: int) -> list[str]:
        rows = self._all(ticket_messages, ticket_messages.c.ticket_id == ticket_id)
        return [m.body for m in rows if m.sender == "agent"]

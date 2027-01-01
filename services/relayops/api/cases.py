"""Ticket, run and proposal endpoints (docs/api/contracts.md)."""

from collections.abc import Sequence
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Path, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints
from sqlalchemy import Engine, Row, Select, select

from relayops.agent import runs
from relayops.agent.service import AgentService
from relayops.db.approvals import Decision, record_decision
from relayops.db.tables import (
    action_proposals,
    agent_runs,
    approvals,
    audit_events,
    ticket_messages,
    tickets,
    tool_invocations,
)
from relayops.mcp_server.schemas import MAX_BIGINT

TicketStatus = Literal[
    "open", "investigating", "awaiting_approval", "awaiting_customer", "escalated", "resolved"
]
ProposalStatus = Literal["pending_approval", "approved", "rejected", "expired", "executed"]
RunStatus = Literal["running", "awaiting_approval", "completed", "escalated", "failed"]

RowId = Annotated[int, Path(ge=1, le=MAX_BIGINT)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=MAX_BIGINT)]


class TicketSummary(BaseModel):
    id: int
    ticket_code: str
    customer_id: int
    status: str
    subject: str
    opened_at: AwareDatetime


class TicketList(BaseModel):
    tickets: list[TicketSummary]


class Message(BaseModel):
    id: int
    sender: str
    body: str
    sent_at: AwareDatetime


class RunSummary(BaseModel):
    run_id: UUID
    status: RunStatus


class TicketDetail(BaseModel):
    ticket: TicketSummary
    messages: list[Message]
    runs: list[RunSummary]


class TimelineEvent(BaseModel):
    kind: Literal["node", "tool", "chunk", "approval"]
    at: AwareDatetime
    detail: dict[str, Any]


class CitationOut(BaseModel):
    source_id: str
    version: int
    section: str


class RunDetail(BaseModel):
    """`cost_known` is false when no prices are configured: then the cost is not zero."""

    run_id: UUID
    ticket_id: int
    status: RunStatus
    timeline: list[TimelineEvent]
    response: str | None
    proposal_id: int | None
    citations: list[CitationOut]
    failure_reason: str | None
    model_id: str | None
    started_at: AwareDatetime
    finished_at: AwareDatetime | None
    input_tokens: int
    output_tokens: int
    cost_usd_micros: int
    cost_known: bool


class Proposal(BaseModel):
    id: int
    run_id: UUID
    ticket_id: int
    action_type: str
    transaction_id: int | None
    card_id: int | None
    amount_paise: int | None
    status: ProposalStatus
    created_at: AwareDatetime
    expires_at: AwareDatetime


class ProposalList(BaseModel):
    proposals: list[Proposal]


class DecisionRequest(BaseModel):
    """`staff_id` comes from the demo staff picker. It is not an authenticated identity."""

    staff_id: Annotated[int, Field(ge=1, le=MAX_BIGINT)]
    decision: Decision
    # A NUL cannot be stored in Postgres text.
    note: Annotated[str, StringConstraints(max_length=1000, pattern=r"^[^\x00]*$")] | None = None


class DecisionResult(BaseModel):
    proposal_id: int
    status: str
    run_resume: Literal["scheduled"]


def _rows(app: Engine, query: Select[Any]) -> Sequence[Row[Any]]:
    with app.connect() as conn:
        return conn.execute(query).all()


def _summary(row: Row[Any]) -> TicketSummary:
    return TicketSummary.model_validate(row, from_attributes=True)


def timeline(
    events: Sequence[Row[Any]], calls: Sequence[Row[Any]], decisions: Sequence[Row[Any]]
) -> list[TimelineEvent]:
    """What happened in a run, oldest first, from its three kinds of records."""
    items: list[TimelineEvent] = []
    for event in events:
        payload = dict(event.payload)
        chunks = payload.pop("chunks", [])
        detail = {"event": event.event_type, **payload}
        items.append(TimelineEvent(kind="node", at=event.occurred_at, detail=detail))
        items += [TimelineEvent(kind="chunk", at=event.occurred_at, detail=c) for c in chunks]
    for call in calls:
        detail = {
            k: getattr(call, k)
            for k in ("stage", "tool", "input", "output", "allowed", "error", "duration_ms")
        }
        items.append(TimelineEvent(kind="tool", at=call.started_at, detail=detail))
    for made in decisions:
        detail = {"decision": made.decision, "staff_id": made.staff_id, "note": made.note}
        items.append(TimelineEvent(kind="approval", at=made.decided_at, detail=detail))
    return sorted(items, key=lambda item: item.at)


def _run_detail(app: Engine, run_id: UUID, cost_known: bool) -> RunDetail:
    found = _rows(app, select(agent_runs).where(agent_runs.c.id == run_id))
    if not found:
        raise HTTPException(404, "run not found")
    [run] = found
    events = _rows(
        app,
        select(audit_events)
        .where(audit_events.c.run_id == run_id, audit_events.c.actor == "agent")
        .order_by(audit_events.c.id),
    )
    calls = _rows(
        app,
        select(tool_invocations)
        .where(tool_invocations.c.run_id == run_id)
        .order_by(tool_invocations.c.id),
    )
    decided = _rows(
        app, select(approvals).where(approvals.c.proposal_id == run.awaiting_proposal_id)
    )
    final = run.final_state or {}
    return RunDetail(
        run_id=run.id,
        ticket_id=run.ticket_id,
        status=run.status,
        timeline=timeline(events, calls, decided),
        response=final.get("response"),
        proposal_id=run.awaiting_proposal_id,
        citations=final.get("citations", []),
        failure_reason=run.failure_reason,
        model_id=run.model_id,
        started_at=run.started_at,
        finished_at=run.finished_at,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        cost_usd_micros=run.cost_usd_micros,
        cost_known=cost_known or run.input_tokens + run.output_tokens == 0,
    )


def case_routes(app: Engine, approver: Engine, agent: AgentService | None) -> APIRouter:
    """`app` logs in as `relay_app`, `approver` as `relay_approver`.

    Without an agent (no model configured) everything can be read but nothing started.
    """
    router = APIRouter()

    def require_agent() -> AgentService:
        if agent is None:
            raise HTTPException(503, "no language model is configured")
        return agent

    @router.get("/tickets")
    def list_tickets(
        status: TicketStatus | None = None, limit: Limit = 50, offset: Offset = 0
    ) -> TicketList:
        query = select(tickets).order_by(tickets.c.opened_at.desc(), tickets.c.id.desc())
        if status is not None:
            query = query.where(tickets.c.status == status)
        return TicketList(
            tickets=[_summary(r) for r in _rows(app, query.limit(limit).offset(offset))]
        )

    @router.get("/tickets/{ticket_id}")
    def get_ticket(ticket_id: RowId) -> TicketDetail:
        found = _rows(app, select(tickets).where(tickets.c.id == ticket_id))
        if not found:
            raise HTTPException(404, "ticket not found")
        messages = _rows(
            app,
            select(ticket_messages)
            .where(ticket_messages.c.ticket_id == ticket_id)
            .order_by(ticket_messages.c.sent_at, ticket_messages.c.id),
        )
        ticket_runs = _rows(
            app,
            select(agent_runs.c.id.label("run_id"), agent_runs.c.status)
            .where(agent_runs.c.ticket_id == ticket_id)
            .order_by(agent_runs.c.started_at.desc()),
        )
        return TicketDetail(
            ticket=_summary(found[0]),
            messages=[Message.model_validate(m, from_attributes=True) for m in messages],
            runs=[RunSummary.model_validate(r, from_attributes=True) for r in ticket_runs],
        )

    @router.post("/tickets/{ticket_id}/runs", status_code=202)
    def start_run(ticket_id: RowId, background: BackgroundTasks) -> RunSummary:
        service = require_agent()
        try:
            run_id = service.start(ticket_id)
        except runs.TicketNotFound:
            raise HTTPException(404, "ticket not found") from None
        except runs.RunActive:
            raise HTTPException(409, "the ticket already has an active run") from None
        background.add_task(service.drive, run_id)
        return RunSummary(run_id=run_id, status="running")

    @router.get("/runs/{run_id}")
    def get_run(run_id: UUID) -> RunDetail:
        return _run_detail(app, run_id, agent is not None and agent.prices is not None)

    @router.post("/runs/{run_id}/resume", status_code=202)
    def resume_run(run_id: UUID, background: BackgroundTasks) -> RunSummary:
        service = require_agent()
        found = _rows(
            app,
            select(agent_runs.c.status, action_proposals.c.status.label("proposal_status"))
            .outerjoin(action_proposals, action_proposals.c.id == agent_runs.c.awaiting_proposal_id)
            .where(agent_runs.c.id == run_id),
        )
        if not found:
            raise HTTPException(404, "run not found")
        [run] = found
        if run.status != "awaiting_approval":
            raise HTTPException(409, "the run is not waiting for approval")
        if run.proposal_status == "pending_approval":
            raise HTTPException(409, "the proposal has not been decided")
        background.add_task(service.resume, run_id)
        return RunSummary(run_id=run_id, status=run.status)

    @router.get("/proposals")
    def list_proposals(
        background: BackgroundTasks,
        status: ProposalStatus = "pending_approval",
        limit: Limit = 50,
        offset: Offset = 0,
    ) -> ProposalList:
        if agent is not None:
            agent.expire_overdue()
            background.add_task(agent.resume_ready)
        query = (
            select(action_proposals)
            .where(action_proposals.c.status == status)
            .order_by(action_proposals.c.created_at, action_proposals.c.id)
            .limit(limit)
            .offset(offset)
        )
        return ProposalList(
            proposals=[Proposal.model_validate(p, from_attributes=True) for p in _rows(app, query)]
        )

    @router.post("/proposals/{proposal_id}/decision")
    def decide(
        proposal_id: RowId, request: DecisionRequest, background: BackgroundTasks
    ) -> DecisionResult:
        """Record the decision first. Resuming is a separate step that can be repeated."""
        service = require_agent()
        outcome = record_decision(
            approver, proposal_id, request.staff_id, request.decision, request.note
        )
        if outcome.reason in ("ok", "proposal_expired"):
            background.add_task(service.resume_proposal, proposal_id)
        if outcome.reason != "ok":
            # An error response would drop the background tasks FastAPI was given.
            raise DecisionRefused(outcome.reason, background)
        return DecisionResult(
            proposal_id=proposal_id, status=str(outcome.status), run_resume="scheduled"
        )

    return router


STATUS_BY_REASON = {"not_found": 404, "staff_not_found": 404, "needs_supervisor": 403}


class DecisionRefused(Exception):
    """The database did not record the decision. `reason` is one of its fixed codes."""

    def __init__(self, reason: str, background: BackgroundTasks) -> None:
        super().__init__(reason)
        self.reason = reason
        self.background = background

    @property
    def status_code(self) -> int:
        return STATUS_BY_REASON.get(self.reason, 409)

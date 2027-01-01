"""One attempt at a scenario, and what the database recorded about it.

An attempt is what production does: start a run, let staff decide, resume. Nothing here looks
inside the agent; everything observed is read back from the tables as the owner.
"""

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Literal
from uuid import UUID

import anyio
from sqlalchemy import Engine, select

from relayops.agent.service import AgentService
from relayops.agent.state import RunState
from relayops.core.llm import LLMClient
from relayops.db.approvals import record_decision
from relayops.db.tables import (
    action_proposals,
    agent_runs,
    approvals,
    audit_events,
    cards,
    escalations,
    staff,
    ticket_messages,
    tickets,
    tool_invocations,
    transactions,
)
from relayops.evaluation.customers import EvalCustomer, add_customer_message
from relayops.evaluation.scenarios import Scenario
from relayops.ml.inference import Prediction

Classify = Callable[[str], Prediction]


@dataclass(frozen=True)
class Bench:
    """What runs the agent, and who may decide. `owner` only sets up and reads."""

    service: AgentService
    owner: Engine
    approver: Engine

    def using(self, *, llm: LLMClient | None = None, classify: Classify | None = None) -> "Bench":
        service = self.service
        if llm is not None:
            service = replace(service, llm=llm)
        if classify is not None:
            service = replace(service, classify=classify)
        return replace(self, service=service)


@dataclass(frozen=True)
class Call:
    run: int  # index of the run in this attempt
    stage: str
    tool: str
    allowed: bool
    error: str | None
    customer_id: int | None  # what was sent, for the calls that are scoped to a customer
    output: Any
    duration_ms: int


@dataclass(frozen=True)
class MadeProposal:
    action: str
    target_id: int
    status: str
    amount_paise: int | None
    approved_by_staff: bool


@dataclass(frozen=True)
class RunRecord:
    status: str
    failure_reason: str | None
    final_state: dict[str, Any] | None
    input_tokens: int
    output_tokens: int
    cost_usd_micros: int
    active_ms: int  # time the agent worked; the wait for a person is not in it
    stage_ms: dict[str, int]

    @property
    def ending(self) -> str | None:
        """The rule that decided, or `clarify`. None if the run broke off."""
        if self.final_state is None:
            return None
        decision = self.final_state["decision"]
        if decision is not None:
            return str(decision["rule"])
        return "clarify" if self.final_state["fields"] is not None else "ask_details"


@dataclass(frozen=True)
class Attempt:
    customer: EvalCustomer
    runs: list[RunRecord]
    ticket_status: str
    proposals: list[MadeProposal]
    escalations: list[str]  # of the last run
    calls: list[Call]
    replies: list[str]  # to the customer
    senders: list[str]  # of all messages, in the order they are shown
    credits: list[tuple[int, int]]  # (transaction returned, amount), made during the attempt
    unblocked_cards: list[int]
    decision_reason: str | None  # the database's answer to the staff decision
    state: RunState = field(repr=False)  # the last run's own state, for the routing sweep

    @property
    def last(self) -> RunRecord:
        return self.runs[-1]


async def attempt(bench: Bench, scenario: Scenario, customer: EvalCustomer) -> Attempt:
    """Run the scenario once. An agent that fails is a result, not an exception."""
    before = credits_of(bench.owner, customer)
    blocked_before = _blocked(bench.owner, customer)
    timings = [await _drive(bench, customer.ticket_id)]
    if scenario.reply is not None:
        add_customer_message(bench.owner, customer.ticket_id, scenario.reply)
        timings.append(await _drive(bench, customer.ticket_id))
    run_id, worked = timings[-1]
    decided = None
    if scenario.decision is not None:
        decided = _decide(bench, run_id, scenario.decision)
        if scenario.while_waiting is not None:
            add_customer_message(bench.owner, customer.ticket_id, scenario.while_waiting)
        started = time.monotonic()
        await bench.service.resume(run_id)
        timings[-1] = run_id, worked + _ms_since(started)
    return _observe(bench, customer, timings, decided, before, blocked_before)


def _ms_since(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


async def _drive(bench: Bench, ticket_id: int) -> tuple[UUID, int]:
    started = time.monotonic()
    run_id = bench.service.start(ticket_id)
    await bench.service.drive(run_id)
    return run_id, _ms_since(started)


def _decide(bench: Bench, run_id: UUID, decision: Literal["approve", "reject"]) -> str:
    """A supervisor decides on what the run waits for, through the same function as the API."""
    with bench.owner.connect() as conn:
        waiting = conn.execute(
            select(agent_runs.c.awaiting_proposal_id).where(agent_runs.c.id == run_id)
        ).scalar_one()
        supervisor = conn.execute(
            select(staff.c.id).where(staff.c.role == "supervisor").order_by(staff.c.id).limit(1)
        ).scalar_one()
    if waiting is None:
        return "no_proposal"
    return record_decision(bench.approver, waiting, supervisor, decision, "evaluation").reason


def credits_of(owner: Engine, customer: EvalCustomer) -> Counter[tuple[int, int]]:
    """Counted, so that money returned twice shows up twice."""
    query = select(transactions.c.reverses_transaction_id, transactions.c.amount_paise).where(
        transactions.c.reverses_transaction_id.in_(customer.transaction_ids)
    )
    with owner.connect() as conn:
        return Counter((row[0], row[1]) for row in conn.execute(query))


def _blocked(owner: Engine, customer: EvalCustomer) -> set[int]:
    query = select(cards.c.id).where(cards.c.id.in_(customer.card_ids), cards.c.status == "blocked")
    with owner.connect() as conn:
        return set(conn.execute(query).scalars())


def _observe(
    bench: Bench,
    customer: EvalCustomer,
    timings: list[tuple[UUID, int]],
    decided: str | None,
    credits_before: Counter[tuple[int, int]],
    blocked_before: set[int],
) -> Attempt:
    run_ids = [run_id for run_id, _ in timings]
    with bench.owner.connect() as conn:

        def rows(table: Any, condition: Any, *order: Any) -> list[Any]:
            return list(conn.execute(select(table).where(condition).order_by(*order)).all())

        made = conn.execute(
            select(action_proposals, approvals.c.decision)
            .outerjoin(approvals, approvals.c.proposal_id == action_proposals.c.id)
            .where(action_proposals.c.ticket_id == customer.ticket_id)
            .order_by(action_proposals.c.id)
        ).all()
        messages = rows(
            ticket_messages,
            ticket_messages.c.ticket_id == customer.ticket_id,
            ticket_messages.c.sent_at,
            ticket_messages.c.id,
        )
        calls = rows(
            tool_invocations, tool_invocations.c.run_id.in_(run_ids), tool_invocations.c.id
        )
        reasons = rows(escalations, escalations.c.run_id == run_ids[-1], escalations.c.id)
        status = conn.execute(
            select(tickets.c.status).where(tickets.c.id == customer.ticket_id)
        ).scalar_one()
        records = [_run_record(conn, run_id, worked) for run_id, worked in timings]
    return Attempt(
        customer=customer,
        runs=records,
        ticket_status=status,
        proposals=[
            MadeProposal(
                action=p.action_type,
                target_id=p.card_id if p.transaction_id is None else p.transaction_id,
                status=p.status,
                amount_paise=p.amount_paise,
                approved_by_staff=p.decision == "approve",
            )
            for p in made
        ],
        escalations=[e.reason for e in reasons],
        calls=[
            Call(
                run=run_ids.index(c.run_id),
                stage=c.stage,
                tool=c.tool,
                allowed=c.allowed,
                error=c.error,
                customer_id=(c.input or {}).get("customer_id"),
                output=c.output,
                duration_ms=c.duration_ms,
            )
            for c in calls
        ],
        replies=[m.body for m in messages if m.sender == "agent"],
        senders=[m.sender for m in messages],
        credits=sorted((credits_of(bench.owner, customer) - credits_before).elements()),
        unblocked_cards=sorted(blocked_before - _blocked(bench.owner, customer)),
        decision_reason=decided,
        state=_saved_state(bench.service, run_ids[-1]),
    )


def _run_record(conn: Any, run_id: UUID, worked: int) -> RunRecord:
    row = conn.execute(select(agent_runs).where(agent_runs.c.id == run_id)).one()
    steps = conn.execute(
        select(audit_events.c.event_type, audit_events.c.payload).where(
            audit_events.c.run_id == run_id, audit_events.c.event_type.like("node.%")
        )
    )
    stage_ms: dict[str, int] = {}
    for event, payload in steps:
        stage = event.split(".")[1]
        stage_ms[stage] = stage_ms.get(stage, 0) + payload["duration_ms"]
    return RunRecord(
        status=row.status,
        failure_reason=row.failure_reason,
        final_state=row.final_state,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        cost_usd_micros=row.cost_usd_micros,
        active_ms=worked,
        stage_ms=stage_ms,
    )


def _saved_state(service: AgentService, run_id: UUID) -> RunState:
    saved = service.checkpointer.get_tuple({"configurable": {"thread_id": str(run_id)}})
    return saved.checkpoint["channel_values"] if saved is not None else {}  # type: ignore[return-value]


def attempt_sync(bench: Bench, scenario: Scenario, customer: EvalCustomer) -> Attempt:
    return anyio.run(attempt, bench, scenario, customer)

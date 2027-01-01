"""The `agent_runs` row: start, count, pause, claim, stop, finish.

Every status change is one conditional UPDATE, so two workers can never both act on a run.

One rule holds throughout: **a run that has a proposal never becomes `failed`.** A person may
still approve that proposal, or already has, and a failed run would leave it stranded.
"""

from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, Connection, Engine, and_, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from relayops.agent.state import Approval
from relayops.core.json_safe import json_safe
from relayops.core.llm import Usage
from relayops.core.sla import due_times
from relayops.db.tables import (
    UNPRICED,
    action_proposals,
    agent_runs,
    audit_events,
    ticket_messages,
    tickets,
)

ACTIVE = ("running", "awaiting_approval")
ONE_ACTIVE_RUN = "agent_runs_one_active_per_ticket"
RESTARTED = "process_restart"

RunEnding = Literal["completed", "escalated"]
TicketEnding = Literal["awaiting_customer", "resolved", "open", "escalated"]

APPROVALS: dict[str, Approval] = {
    "approved": "approved",
    "executed": "approved",  # by an earlier run for the same target; execute returns its result
    "rejected": "rejected",
    "expired": "expired",
}


class TicketNotFound(Exception):
    """No such ticket."""


class RunActive(Exception):
    """The ticket already has a run that is working or waiting."""


@dataclass(frozen=True)
class Ending:
    run: RunEnding
    ticket: TicketEnding
    response: str
    final_state: dict[str, Any]


def customer_messages(conn: Connection, customer_id: int) -> int:
    """How much this customer has written so far, in all tickets. Messages are never deleted.

    Counted and not dated: `sent_at` is the customer's time, not the moment the row appeared.
    """
    return conn.execute(
        select(func.count())
        .select_from(ticket_messages)
        .join(tickets, tickets.c.id == ticket_messages.c.ticket_id)
        .where(tickets.c.customer_id == customer_id, ticket_messages.c.sender == "customer")
    ).scalar_one()


def record_event(conn: Connection, run_id: UUID, event_type: str, payload: dict[str, Any]) -> None:
    conn.execute(
        insert(audit_events).values(
            run_id=run_id, actor="agent", event_type=event_type, payload=json_safe(payload)
        )
    )


def start(app: Engine, ticket_id: int, model_id: str) -> UUID:
    """Create a run and mark the ticket as being worked on."""
    try:
        with app.begin() as conn:
            ticket = conn.execute(select(tickets).where(tickets.c.id == ticket_id)).one_or_none()
            if ticket is None:
                raise TicketNotFound(f"ticket {ticket_id} does not exist")
            run_id: UUID = conn.execute(
                insert(agent_runs)
                .values(ticket_id=ticket_id, model_id=model_id)
                .returning(agent_runs.c.id)
            ).scalar_one()
            due = due_times(ticket.opened_at)
            conn.execute(
                update(tickets)
                .where(tickets.c.id == ticket_id)
                .values(
                    status="investigating",
                    first_response_due_at=func.coalesce(
                        tickets.c.first_response_due_at, due.first_response
                    ),
                    resolution_due_at=func.coalesce(tickets.c.resolution_due_at, due.resolution),
                )
            )
            # Before the messages are read, so one that comes in between counts as new.
            written = customer_messages(conn, ticket.customer_id)
            started = {"ticket_id": ticket_id, "model": model_id, "customer_messages": written}
            record_event(conn, run_id, "run.started", started)
            return run_id
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != ONE_ACTIVE_RUN:
            raise
    raise RunActive(f"ticket {ticket_id} already has an active run")


def add_usage(app: Engine, run_id: UUID, usage: Usage, cost_usd_micros: int | None) -> None:
    """Add one model call. Without a price (None) the run is marked: its cost is not known."""
    with app.begin() as conn:
        if cost_usd_micros is None and usage.input_tokens + usage.output_tokens:
            record_event(conn, run_id, UNPRICED, {})
        conn.execute(
            update(agent_runs)
            .where(agent_runs.c.id == run_id)
            .values(
                input_tokens=agent_runs.c.input_tokens + usage.input_tokens,
                output_tokens=agent_runs.c.output_tokens + usage.output_tokens,
                cost_usd_micros=agent_runs.c.cost_usd_micros + (cost_usd_micros or 0),
            )
        )


def attach_proposal(app: Engine, run_id: UUID, proposal_id: int, interim: str | None) -> None:
    """Remember the proposal this run waits on and, the first time, tell the customer.

    `interim` is None if the proposal was decided before.
    """
    with app.begin() as conn:
        attached = conn.execute(
            update(agent_runs)
            .where(agent_runs.c.id == run_id, agent_runs.c.awaiting_proposal_id.is_(None))
            .values(awaiting_proposal_id=proposal_id)
            .returning(agent_runs.c.ticket_id)
        ).scalar_one_or_none()
        if attached is not None and interim is not None:
            _send(conn, attached, interim)


def _send(conn: Connection, ticket_id: int, body: str) -> None:
    conn.execute(
        insert(ticket_messages).values(
            ticket_id=ticket_id, sender="agent", body=body, sent_at=func.now()
        )
    )


def _set_ticket(conn: Connection, ticket_id: int, status: str) -> None:
    conn.execute(update(tickets).where(tickets.c.id == ticket_id).values(status=status))


def pause(app: Engine, run_id: UUID) -> None:
    """The graph stopped at the approval step."""
    with app.begin() as conn:
        ticket_id = conn.execute(
            update(agent_runs)
            .where(
                agent_runs.c.id == run_id,
                agent_runs.c.status == "running",
                agent_runs.c.awaiting_proposal_id.is_not(None),
            )
            .values(status="awaiting_approval")
            .returning(agent_runs.c.ticket_id)
        ).scalar_one()
        _set_ticket(conn, ticket_id, "awaiting_approval")


def claim(app: Engine, run_id: UUID) -> Approval | None:
    """Take a waiting run whose proposal is no longer pending, and say how it was decided.

    None if the run is not waiting, somebody else took it, or nothing was decided yet.
    """
    with app.begin() as conn:
        status = conn.execute(
            update(agent_runs)
            .where(
                agent_runs.c.id == run_id,
                agent_runs.c.status == "awaiting_approval",
                action_proposals.c.id == agent_runs.c.awaiting_proposal_id,
                action_proposals.c.status != "pending_approval",
            )
            .values(status="running", failure_reason=None)
            .returning(action_proposals.c.status)
        ).scalar_one_or_none()
    return None if status is None else APPROVALS[status]


def waiting_on(app: Engine, proposal_id: int) -> list[UUID]:
    """Every run that waits on this proposal, whichever run made it."""
    with app.connect() as conn:
        query = select(agent_runs.c.id).where(
            agent_runs.c.status == "awaiting_approval",
            agent_runs.c.awaiting_proposal_id == proposal_id,
        )
        return list(conn.execute(query).scalars())


def ready_to_resume(app: Engine) -> list[UUID]:
    """Waiting runs whose proposal was decided or has expired.

    Not those that stopped on an error: only a person asks for another attempt at those.
    """
    with app.connect() as conn:
        query = (
            select(agent_runs.c.id)
            .join(action_proposals, action_proposals.c.id == agent_runs.c.awaiting_proposal_id)
            .where(
                agent_runs.c.status == "awaiting_approval",
                action_proposals.c.status != "pending_approval",
                or_(
                    agent_runs.c.failure_reason.is_(None),
                    agent_runs.c.failure_reason == RESTARTED,
                ),
            )
            .order_by(agent_runs.c.started_at)
        )
        return list(conn.execute(query).scalars())


def stop(app: Engine, run_id: UUID, reason: str) -> None:
    """End a run that broke off: `failed`, or back to waiting if it has a proposal."""
    with app.begin() as conn:
        _stop(conn, agent_runs.c.id == run_id, reason)


def stop_orphans(app: Engine) -> None:
    """At startup nothing can still be running: those runs died with the last process."""
    with app.begin() as conn:
        _stop(conn, agent_runs.c.status == "running", RESTARTED)


def _stop(conn: Connection, which: ColumnElement[bool], reason: str) -> None:
    # Also look for a proposal by run: the insert can be committed without the run knowing it.
    rows = conn.execute(
        select(
            agent_runs.c.id,
            agent_runs.c.ticket_id,
            func.coalesce(
                agent_runs.c.awaiting_proposal_id,
                select(func.max(action_proposals.c.id))
                .where(action_proposals.c.run_id == agent_runs.c.id)
                .scalar_subquery(),
            ).label("proposal_id"),
        )
        .where(and_(which, agent_runs.c.status == "running"))
        .with_for_update()
    ).all()
    for row in rows:
        waits = row.proposal_id is not None
        conn.execute(
            update(agent_runs)
            .where(agent_runs.c.id == row.id)
            .values(
                status="awaiting_approval" if waits else "failed",
                awaiting_proposal_id=row.proposal_id,
                failure_reason=reason,
                finished_at=None if waits else func.now(),
            )
        )
        # Back in the queue: a failed run has told the customer nothing.
        _set_ticket(conn, row.ticket_id, "awaiting_approval" if waits else "open")
        record_event(conn, row.id, "run.stopped", {"reason": reason, "waits_on": row.proposal_id})


def finish(app: Engine, run_id: UUID, ending: Ending) -> bool:
    """Send the reply and close the run, in one transaction. False if it was closed before."""
    with app.begin() as conn:
        ticket_id = conn.execute(
            update(agent_runs)
            .where(agent_runs.c.id == run_id, agent_runs.c.status == "running")
            .values(
                status=ending.run,
                finished_at=func.now(),
                failure_reason=None,
                final_state=json_safe(ending.final_state),
            )
            .returning(agent_runs.c.ticket_id)
        ).scalar_one_or_none()
        if ticket_id is None:
            return False
        _send(conn, ticket_id, ending.response)
        _set_ticket(conn, ticket_id, ending.ticket)
        return True

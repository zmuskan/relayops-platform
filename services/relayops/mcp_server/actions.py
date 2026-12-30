"""Tools that write: propose, escalate, execute. Called by agent code, never by the model.

None of them decides whether an action is allowed. A proposal is checked and completed by
the `prepare_proposal` trigger, and execution by `execute_approved_action` (migration 0007).

Safety-critical: lead engineer only (AGENTS.md §5).
"""

from uuid import UUID

from sqlalchemy import BigInteger, Connection, func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError

from relayops.db.tables import action_proposals, agent_runs, escalations, tickets
from relayops.mcp_server.schemas import (
    ActionType,
    EscalationReason,
    EscalationResult,
    ExecutionResult,
    ProposalResult,
)

PROPOSAL_REFUSED = "RL001"  # SQLSTATE raised by the prepare_proposal trigger


class RunError(Exception):
    """The run cannot do this: it does not exist, or it has already finished."""


def _run_ticket(conn: Connection, run_id: UUID) -> tuple[int, int, str]:
    """The ticket the run works on, that ticket's customer, and the run's status."""
    row = conn.execute(
        select(tickets.c.id, tickets.c.customer_id, agent_runs.c.status)
        .join(agent_runs, agent_runs.c.ticket_id == tickets.c.id)
        .where(agent_runs.c.id == run_id)
    ).one_or_none()
    if row is None:
        raise RunError(f"run {run_id} does not exist")
    return row.id, row.customer_id, row.status


def _existing_proposal(
    conn: Connection,
    customer_id: int,
    action_type: ActionType,
    transaction_id: int | None,
    card_id: int | None,
) -> ProposalResult | None:
    """A live proposal for the same target, made by any run for this customer."""
    # Money goes back once, so an executed refund still counts. A card can be blocked again.
    live = ["pending_approval", "approved"]
    if action_type != "card_unblock":
        live.append("executed")
    # Compare one column only: `== None` becomes IS NULL and matches unrelated proposals.
    same_target = (
        action_proposals.c.card_id == card_id
        if action_type == "card_unblock"
        else action_proposals.c.transaction_id == transaction_id
    )
    row = conn.execute(
        select(
            action_proposals,
            (action_proposals.c.expires_at <= func.clock_timestamp()).label("overdue"),
        )
        .join(tickets, action_proposals.c.ticket_id == tickets.c.id)
        .where(
            tickets.c.customer_id == customer_id,
            action_proposals.c.action_type == action_type,
            same_target,
            action_proposals.c.status.in_(live),
        )
    ).one_or_none()
    if row is None:
        return None
    if row.status != "executed" and row.overdue:
        return ProposalResult(status="refused", reason="expired_proposal")
    return ProposalResult(
        status=row.status,
        proposal_id=row.id,
        run_id=row.run_id,
        existing=True,
        amount_paise=row.amount_paise,
    )


def propose(
    conn: Connection,
    run_id: UUID,
    action_type: ActionType,
    transaction_id: int | None,
    card_id: int | None,
) -> ProposalResult:
    """Insert a proposal naming only its target; the database fills in everything else."""
    ticket_id, customer_id, run_status = _run_ticket(conn, run_id)
    if run_status not in ("running", "awaiting_approval"):  # nobody would wait for the decision
        raise RunError(f"run {run_id} has finished")
    existing = _existing_proposal(conn, customer_id, action_type, transaction_id, card_id)
    if existing is not None:
        return existing
    try:
        with conn.begin_nested():
            created = conn.execute(
                insert(action_proposals)
                .values(
                    run_id=run_id,
                    ticket_id=ticket_id,
                    action_type=action_type,
                    transaction_id=transaction_id,
                    card_id=card_id,
                )
                .on_conflict_do_nothing()
                .returning(action_proposals.c.id, action_proposals.c.amount_paise)
            ).one_or_none()
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) != PROPOSAL_REFUSED or exc.orig is None:
            raise
        return ProposalResult(status="refused", reason=exc.orig.diag.message_detail)  # type: ignore[attr-defined]
    if created is None:  # another run inserted the same proposal after our first look
        concurrent = _existing_proposal(conn, customer_id, action_type, transaction_id, card_id)
        if concurrent is None:
            raise RuntimeError("proposal conflicted with one that is no longer live")
        return concurrent
    return ProposalResult(
        status="pending_approval",
        proposal_id=created.id,
        run_id=run_id,
        amount_paise=created.amount_paise,
    )


def escalate(conn: Connection, run_id: UUID, reason: EscalationReason) -> EscalationResult:
    """Repeating a call after an unknown outcome returns the first escalation."""
    ticket_id, _, _ = _run_ticket(conn, run_id)
    created = conn.execute(
        insert(escalations)
        .values(run_id=run_id, ticket_id=ticket_id, reason=reason)
        .on_conflict_do_nothing()
        .returning(escalations.c.id)
    ).scalar_one_or_none()
    if created is not None:
        return EscalationResult(escalation_id=created, existing=False)
    existing = conn.execute(
        select(escalations.c.id).where(
            escalations.c.run_id == run_id, escalations.c.reason == reason
        )
    ).scalar_one()
    return EscalationResult(escalation_id=existing, existing=True)


def execute(conn: Connection, run_id: UUID, proposal_id: int) -> ExecutionResult:
    """Ask the database to execute. A run may only name a proposal it made or waits on."""
    belongs_to_run = conn.execute(
        select(action_proposals.c.id)
        .join(agent_runs, agent_runs.c.id == run_id)
        .where(
            action_proposals.c.id == proposal_id,
            or_(
                action_proposals.c.run_id == run_id,
                agent_runs.c.awaiting_proposal_id == proposal_id,
            ),
        )
    ).one_or_none()
    if belongs_to_run is None:
        return ExecutionResult(
            proposal_id=proposal_id, status=None, reason="not_found", execution_result=None
        )
    call = func.execute_approved_action(literal(proposal_id, BigInteger)).table_valued(
        "status", "reason", "result"
    )
    row = conn.execute(select(call)).one()
    return ExecutionResult(
        proposal_id=proposal_id, status=row.status, reason=row.reason, execution_result=row.result
    )

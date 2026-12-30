"""Typed calls to the decision functions of migration 0007.

`record_decision` is the only way an approval is ever written, and only `relay_approver`
may call it. The rules live in the database; this module only passes values through.

Safety-critical: lead engineer only (AGENTS.md §5).
"""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import BigInteger, Engine, Text, func, literal, select

Decision = Literal["approve", "reject"]


@dataclass(frozen=True)
class DecisionOutcome:
    """`reason` is `ok` when recorded; otherwise nothing was recorded and it says why."""

    status: str | None  # the proposal's status now; None if there is no such proposal
    reason: str


def record_decision(
    approver_engine: Engine, proposal_id: int, staff_id: int, decision: Decision, note: str | None
) -> DecisionOutcome:
    """Record a human decision. A refusal such as `needs_supervisor` leaves it pending."""
    call = func.record_decision(
        literal(proposal_id, BigInteger),
        literal(staff_id, BigInteger),
        literal(decision, Text),
        literal(note, Text),
    ).table_valued("status", "reason", "result")
    with approver_engine.begin() as conn:
        row = conn.execute(select(call.c.status, call.c.reason)).one()
    return DecisionOutcome(row.status, row.reason)


def expire_proposals(app_engine: Engine) -> list[tuple[int, UUID]]:
    """Expire overdue proposals; return (proposal id, id of the run that proposed it)."""
    call = func.expire_proposals().table_valued("proposal_id", "run_id")
    with app_engine.begin() as conn:
        return [(row.proposal_id, row.run_id) for row in conn.execute(select(call))]

"""What an approver sees. Reading only: decisions are in `cases.py`."""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import Engine, Row, select

from relayops.api.params import RowId, RunStatus
from relayops.core.policy import SUPERVISOR_APPROVAL_MIN_PAISE
from relayops.db import console
from relayops.db.tables import approvals
from relayops.mcp_server.reads import mask_account_number
from relayops.mcp_server.schemas import ActionType, CardRef

ProposalStatus = Literal["pending_approval", "approved", "rejected", "expired", "executed"]
ProposalFilter = ProposalStatus | Literal["decided"]


class Proposal(BaseModel):
    """`needs_supervisor` is a hint for the screen. The database enforces it."""

    id: int
    run_id: UUID
    ticket_id: int
    ticket_code: str
    customer_code: str
    customer_name: str
    action_type: ActionType
    transaction_id: int | None
    card_id: int | None
    amount_paise: int | None
    needs_supervisor: bool
    status: ProposalStatus
    created_at: AwareDatetime
    expires_at: AwareDatetime
    executed_at: AwareDatetime | None
    decided_at: AwareDatetime | None
    decided_by: str | None


class ProposalList(BaseModel):
    proposals: list[Proposal]
    total: int


class TransactionRecord(BaseModel):
    transaction_id: int
    masked_account_number: str
    direction: str
    amount_paise: int
    rail: str
    status: str
    reference: str
    counterparty: str
    merchant: str | None
    posted_at: AwareDatetime | None
    created_at: AwareDatetime
    reversed_by_transaction_id: int | None


class RecordedDecision(BaseModel):
    decision: Literal["approve", "reject"]
    staff_id: int
    note: str | None
    decided_at: AwareDatetime


class WaitingRun(BaseModel):
    run_id: UUID
    ticket_id: int
    status: RunStatus
    failure_reason: str | None


class ProposalDetail(BaseModel):
    """`runs` are the runs tied to this proposal; a later run can wait on an earlier one's,
    also from another ticket of the same customer. An approver should see those tickets too."""

    proposal: Proposal
    kyc_status: str
    transaction: TransactionRecord | None
    card: CardRef | None
    decision: RecordedDecision | None
    execution_result: dict[str, Any] | None
    runs: list[WaitingRun]


def transaction_record(row: Row[Any]) -> TransactionRecord:
    fields = {**row._mapping, "masked_account_number": mask_account_number(row.account_number)}
    return TransactionRecord.model_validate(fields)


def _proposal(row: Row[Any]) -> Proposal:
    amount = row.amount_paise
    limit_reached = amount is not None and amount >= SUPERVISOR_APPROVAL_MIN_PAISE
    return Proposal.model_validate({**row._mapping, "needs_supervisor": limit_reached})


def proposal_list(app: Engine, status: ProposalFilter, limit: int, offset: int) -> ProposalList:
    with app.connect() as conn:
        rows, total = console.proposal_page(conn, status, limit, offset)
    return ProposalList(proposals=[_proposal(r) for r in rows], total=total)


def proposal_routes(app: Engine) -> APIRouter:
    router = APIRouter()

    @router.get("/proposals/{proposal_id}")
    def get_proposal(proposal_id: RowId) -> ProposalDetail:
        with app.connect() as conn:
            row = console.proposal_by_id(conn, proposal_id)
            decided = conn.execute(
                select(approvals).where(approvals.c.proposal_id == proposal_id)
            ).one_or_none()
            transaction = card = None
            if row.transaction_id is not None:
                transaction = transaction_record(
                    console.transaction_by_id(conn, row.transaction_id)
                )
            if row.card_id is not None:
                found = console.card_by_id(conn, row.card_id)
                card = CardRef.model_validate(found, from_attributes=True)
            waiting = console.runs_waiting_on(conn, proposal_id)
        return ProposalDetail(
            proposal=_proposal(row),
            kyc_status=row.kyc_status,
            transaction=transaction,
            card=card,
            decision=RecordedDecision.model_validate(decided, from_attributes=True)
            if decided
            else None,
            execution_result=row.execution_result,
            runs=[
                WaitingRun(
                    run_id=r.id,
                    ticket_id=r.ticket_id,
                    status=r.status,
                    failure_reason=r.failure_reason,
                )
                for r in waiting
            ],
        )

    return router

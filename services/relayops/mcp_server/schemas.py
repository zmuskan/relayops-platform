"""Inputs and outputs of the MCP tools. Money is integer paise; times are UTC.

Lookups answer `found: false` both for a missing record and for another customer's record,
so a caller cannot learn that a foreign id exists.
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

MAX_BIGINT = 2**63 - 1

RecordId = Annotated[int, Field(ge=1, le=MAX_BIGINT)]
ActionType = Literal["reversal", "refund", "card_unblock"]
EscalationReason = Literal[
    "repeat_contact",
    "high_amount",
    "incomplete_evidence",
    "low_confidence",
    "rejected_proposal",
    "expired_proposal",
    "action_refused",
    "transfer_overdue",
    "suspected_fraud",
    "dispute_review",
]


class AccountRef(BaseModel):
    account_id: int
    masked_account_number: str
    status: str


class CardRef(BaseModel):
    card_id: int
    last4: str
    status: str
    blocked_reason: str | None


class CustomerProfile(BaseModel):
    customer_code: str
    full_name: str
    kyc_status: str
    accounts: list[AccountRef]
    cards: list[CardRef]


class CustomerProfileResult(BaseModel):
    found: bool
    profile: CustomerProfile | None = None


class AccountSummary(BaseModel):
    account_id: int
    masked_account_number: str
    account_type: str
    status: str
    balance_paise: int


class AccountSummaryResult(BaseModel):
    found: bool
    account: AccountSummary | None = None


class HistoryEntry(BaseModel):
    transaction_id: int
    direction: str
    amount_paise: int
    rail: str
    status: str
    merchant: str | None
    posted_at: datetime | None
    created_at: datetime


class TransactionHistoryResult(BaseModel):
    found: bool
    transactions: list[HistoryEntry] = []


class TransactionStatus(BaseModel):
    transaction_id: int
    status: str
    amount_paise: int
    posted_at: datetime | None
    updated_at: datetime
    reversed_by_transaction_id: int | None


class TransactionStatusResult(BaseModel):
    found: bool
    transaction: TransactionStatus | None = None


class TransferDetails(BaseModel):
    transaction_id: int
    rail: str
    reference: str
    counterparty: str
    direction: str
    amount_paise: int
    status: str
    posted_at: datetime | None
    created_at: datetime
    updated_at: datetime
    reversed_by_transaction_id: int | None


class TransferDetailsResult(BaseModel):
    found: bool
    transfer: TransferDetails | None = None


class TicketRef(BaseModel):
    ticket_code: str
    status: str
    subject: str  # written by the customer: untrusted text
    opened_at: datetime
    workflow: str | None


class TicketHistoryResult(BaseModel):
    tickets: list[TicketRef]


class PolicyChunk(BaseModel):
    source_id: str
    version: int
    section: str
    content: str
    score: float


class KnowledgeSearchResult(BaseModel):
    """`sufficient` false means the policies do not cover the query: do not answer from them."""

    sufficient: bool
    chunks: list[PolicyChunk]


class ProposalResult(BaseModel):
    """`refused` creates nothing; `reason` says why. Otherwise `status` is the proposal's own."""

    status: Literal["pending_approval", "approved", "executed", "refused"]
    reason: str | None = None
    proposal_id: int | None = None
    run_id: UUID | None = None  # the run that made the proposal; an existing one may be older
    existing: bool = False
    amount_paise: int | None = None


class EscalationResult(BaseModel):
    escalation_id: int
    existing: bool


class ExecutionResult(BaseModel):
    """Only `ok` and `already_executed` mean the action took effect."""

    proposal_id: int
    status: str | None
    reason: str
    execution_result: dict[str, Any] | None

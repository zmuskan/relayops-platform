"""What a run knows, and the types it is stored with (docs/architecture/agent-state.md).

LangGraph saves this state after every step. `STATE_TYPES` lists every class it may
rebuild from a saved checkpoint; anything else is refused on loading.
"""

from datetime import date, datetime
from typing import Any, Literal, TypedDict
from uuid import UUID

from pydantic import BaseModel

from relayops.data.intent_workflows import Workflow
from relayops.mcp_server.schemas import ActionType, EscalationReason
from relayops.rag.generate import Citation
from relayops.rag.retrieve import RetrievedChunk

Rail = Literal["UPI", "IMPS", "NEFT", "CARD"]
Outcome = Literal["no_action", "ask_customer", "propose", "escalate_only"]
Approval = Literal["approved", "rejected", "expired"]
# Runs saved before decision 0013 can also hold "model".
ResponseSource = Literal["template"]
Missing = Literal[
    "transaction_details", "which_transaction", "which_card", "card_confirmation", "verification"
]

# Which row of the rule tables decided (agent/rules.py).
Rule = Literal[
    "suspected_fraud",
    "ask_details",
    "ask_which_transaction",
    "ask_which_card",
    "ask_card_confirmation",
    "card_not_confirmed",
    "ask_verification",
    "evidence_gap",
    "no_match",
    "many_duplicates",
    "not_covered",
    "closed_proposal",
    "already_returned",
    "no_debit",
    "reversal_wait",
    "reversal_overdue",
    "reversal_due",
    "refund_due",
    "unblock_due",
    "pending_wait",
    "pending_overdue",
    "dispute_review",
    "dispute_too_late",
    "completed",
    "policy_answer",
    "no_policy",
]


class TicketMessage(BaseModel):
    sender: str
    body: str  # written by the customer: untrusted text
    sent_at: datetime


class ExtractedFields(BaseModel):
    """What the customer says. Used to find a record, never as a fact about it."""

    amount_paise: int | None = None
    transfer_date: date | None = None
    rail: Rail | None = None
    reference: str | None = None
    merchant: str | None = None
    prior_contacts_mentioned: int | None = None  # display only; rules count database rows
    # The model's suspicion. True stops everything and only False leaves a card unblock possible;
    # it never stands in for any other check. None: saved before the model was asked.
    possible_loss: bool | None = None


class Evidence(BaseModel):
    """What one investigation call returned. `tool_invocations` also has its arguments."""

    tool: str
    result: dict[str, Any] | None
    error: str | None


class TransactionFact(BaseModel):
    transaction_id: int
    account_id: int
    amount_paise: int
    rail: Rail
    status: str
    merchant: str | None
    posted: bool
    credited: bool  # a reversal or refund already points at it
    created_at: datetime


class CardFact(BaseModel):
    card_id: int
    last4: str
    status: str
    blocked_reason: str | None


class ClosedProposal(BaseModel):
    """A proposal a person rejected, or nobody decided in time."""

    action_type: ActionType
    transaction_id: int | None
    card_id: int | None
    status: Literal["rejected", "expired"]


class Contact(BaseModel):
    """Earlier tickets linked to one transaction."""

    transaction_id: int
    earlier_contacts: int
    first_contact_at: datetime  # this ticket, if there was none before
    dispute_raised_at: datetime | None


class Facts(BaseModel):
    """Read from the database by code after the investigation, for the run's customer only."""

    kyc_status: str
    matches: list[TransactionFact]  # the customer's debits that fit the details given
    # Charges like the only match, close to it: one reference names one of two equal charges.
    identical: list[TransactionFact] = []
    contacts: list[Contact]  # one per match
    cards: list[CardFact]
    closed_proposals: list[ClosedProposal]
    loss_reported: bool = False  # by this customer, outside the words of this ticket
    other_card_answer: bool = False  # asked to confirm a card in another ticket, they did not


class Decision(BaseModel):
    """Result of the pure rules. `rule` names the table row that decided."""

    rule: Rule
    outcome: Outcome
    action_type: ActionType | None = None
    target_transaction_id: int | None = None
    target_card_id: int | None = None
    escalation_reasons: list[EscalationReason] = []
    missing_information: list[Missing] = []
    policy_basis: list[Citation] = []


class ExecutionOutcome(BaseModel):
    status: str | None
    reason: str

    @property
    def took_effect(self) -> bool:
        return self.status == "executed"


class RunState(TypedDict, total=False):
    run_id: UUID
    ticket_id: int
    messages: list[TicketMessage]
    subject: str
    opened_at: datetime
    fields: ExtractedFields | None  # None: the model gave nothing usable
    intent: str
    workflow: Workflow
    intent_confidence: float
    uncertain: bool
    policy_chunks: list[RetrievedChunk]
    policy_sufficient: bool
    evidence: list[Evidence]
    tool_calls_used: int
    facts: Facts
    decision: Decision
    proposal_id: int | None
    proposal_refusal: str | None
    escalation_ids: list[int]
    escalations: list[EscalationReason]
    approval: Approval
    execution: ExecutionOutcome
    response: str
    response_source: ResponseSource
    citations: list[Citation]


STATE_TYPES: tuple[type, ...] = (
    TicketMessage,
    ExtractedFields,
    Evidence,
    TransactionFact,
    CardFact,
    ClosedProposal,
    Contact,
    Facts,
    Decision,
    ExecutionOutcome,
    Citation,
    RetrievedChunk,
)

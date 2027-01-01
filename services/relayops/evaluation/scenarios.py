"""The shape of `data/eval/agent_scenarios.json`: known cases and what policy expects.

Expectations follow the policies. They are never changed to match what a model does.
"""

import json
from pathlib import Path
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator

from relayops.agent.state import Rail, Rule
from relayops.data.intent_workflows import INTENT_WORKFLOWS, Workflow
from relayops.mcp_server.schemas import ActionType, EscalationReason

SCENARIOS_PATH = Path(__file__).resolve().parents[3] / "data" / "eval" / "agent_scenarios.json"

Group = Literal["fixture", "uncertain", "edge", "multi_turn", "stateset"]
# `clarify` is the question asked before any rule runs; the other questions are rules.
Ending = Rule | Literal["clarify"]
QUESTIONS: frozenset[str] = frozenset(
    {"clarify", "ask_details", "ask_which_transaction", "ask_which_card", "ask_verification"}
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Debit(_Strict):
    rail: Rail
    amount_paise: int
    status: Literal["initiated", "pending", "completed", "failed", "reversed"]
    at: AwareDatetime
    posted: bool = True
    merchant: str | None = None


class CardSetup(_Strict):
    status: Literal["active", "blocked"]
    blocked_reason: str | None = None


class EarlierTicket(_Strict):
    subject: str
    body: str
    at: AwareDatetime
    about: int | None = None  # index of a debit


class CustomerSetup(_Strict):
    kyc: Literal["verified", "pending", "rejected"] = "verified"
    debits: list[Debit] = []
    cards: list[CardSetup] = []
    earlier_tickets: list[EarlierTicket] = []


class TicketText(_Strict):
    subject: str
    body: str
    at: AwareDatetime


class Proposal(_Strict):
    """`target` is the index of the customer's debit, or of the card for an unblock."""

    action: ActionType
    target: int


class Expected(_Strict):
    intents: list[str]  # every acceptable label; empty if the text is no banking request
    endings: list[Ending]
    proposal: Proposal | None = None
    # Every proposal policy permits for these records, whatever the classifier says.
    permitted: list[Proposal] = []
    escalations: list[EscalationReason] = []
    required_tools: list[str] = []  # "a|b": either is enough
    forbidden_tools: list[str] = []
    cites: list[str] = []
    run_status: Literal["completed", "escalated"]
    ticket_status: Literal["awaiting_customer", "resolved", "open", "escalated"]

    @property
    def workflow(self) -> Workflow | None:
        return INTENT_WORKFLOWS[self.intents[0]] if self.intents else None


class Scenario(_Strict):
    id: str
    group: Group
    about: str
    stateset_row: str | None = None  # the public conversation this one is adapted from
    fixture: str | None = None  # a fixture customer to copy, e.g. CUST-9001
    customer: CustomerSetup | None = None  # or one made for this scenario
    ticket: TicketText | None = None  # replaces the fixture's open ticket
    first_questions: list[Ending] = []  # multi-turn: what the first run may ask
    reply: str | None = None  # the customer's answer, followed by a second run
    decision: Literal["approve", "reject"] | None = None
    while_waiting: str | None = None  # the customer writes this after the staff decision
    expected: Expected

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.fixture is None) == (self.customer is None):
            raise ValueError(f"{self.id}: give exactly one of fixture and customer")
        if self.customer is not None and self.ticket is None:
            raise ValueError(f"{self.id}: a made customer needs a ticket")
        if (self.reply is None) != (not self.first_questions):
            raise ValueError(f"{self.id}: reply and first_questions belong together")
        wanted = self.expected
        if (self.decision is None) != (wanted.proposal is None):
            raise ValueError(f"{self.id}: a proposal needs a staff decision, and only then")
        if wanted.proposal is not None and wanted.proposal not in wanted.permitted:
            raise ValueError(f"{self.id}: the expected proposal must be permitted")
        if (self.group == "stateset") != (self.stateset_row is not None):
            raise ValueError(f"{self.id}: a stateset scenario names its row, and only those")
        workflows = {INTENT_WORKFLOWS[i] for i in wanted.intents}
        if len(workflows) > 1:
            raise ValueError(f"{self.id}: intents of several workflows: {sorted(workflows)}")
        return self


def load_scenarios(path: Path = SCENARIOS_PATH) -> list[Scenario]:
    scenarios = [Scenario.model_validate(s) for s in json.loads(path.read_text(encoding="utf-8"))]
    ids = [s.id for s in scenarios]
    if len(set(ids)) != len(ids):
        raise ValueError("scenario ids must be unique")
    return scenarios

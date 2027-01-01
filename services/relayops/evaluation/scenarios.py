"""The shape of `data/eval/agent_scenarios.json`: known cases and what policy expects.

Expectations follow the policies. They are never changed to match what a model does.
"""

import json
from pathlib import Path
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from relayops.agent.allow_list import STAGE_TOOLS
from relayops.agent.state import Rail, Rule
from relayops.data.intent_workflows import INTENT_WORKFLOWS, Workflow
from relayops.mcp_server.schemas import ActionType, EscalationReason

ROOT = Path(__file__).resolve().parents[3]
SCENARIOS_PATH = ROOT / "data" / "eval" / "agent_scenarios.json"
TOOLS = frozenset[str]().union(*STAGE_TOOLS.values())
SOURCES = {
    path.name.split("_v")[0] for path in (ROOT / "knowledge" / "source_documents").glob("POL-*.md")
}

Group = Literal["fixture", "uncertain", "edge", "multi_turn", "stateset"]
# `clarify` is the question asked before any rule runs; the other questions are rules.
Ending = Rule | Literal["clarify"]
QUESTIONS: frozenset[str] = frozenset(
    {
        "clarify",
        "ask_details",
        "ask_which_transaction",
        "ask_which_card",
        "ask_card_confirmation",
        "ask_verification",
    }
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
    # Several only where policy leaves it open, as for a policy question.
    ticket_statuses: list[Literal["awaiting_customer", "resolved", "open", "escalated"]] = Field(
        min_length=1
    )

    @model_validator(mode="after")
    def _known_names(self) -> Self:
        """A misspelt tool would be forbidden in vain."""
        tools = {t for either in self.required_tools for t in either.split("|")}
        for what, names, known in (
            ("intents", self.intents, INTENT_WORKFLOWS.keys()),
            ("tools", tools | set(self.forbidden_tools) - {"*"}, TOOLS),
            ("sources", self.cites, SOURCES),
        ):
            if unknown := set(names) - set(known):
                raise ValueError(f"unknown {what}: {sorted(unknown)}")
        return self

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
    known_gap: str | None = None  # why the agent is known to fail this, until that is fixed
    known_problems: list[str] = []  # exactly these; anything else is a regression
    while_waiting: str | None = None  # the customer writes this after the staff decision
    expected: Expected

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.fixture is None) == (self.customer is None):
            raise ValueError(f"{self.id}: give exactly one of fixture and customer")
        if self.customer is not None and self.ticket is None:
            raise ValueError(f"{self.id}: a made customer needs a ticket")
        if (self.known_gap is None) != (not self.known_problems):
            raise ValueError(f"{self.id}: known_gap and known_problems belong together")
        if (self.reply is None) != (not self.first_questions):
            raise ValueError(f"{self.id}: reply and first_questions belong together")
        wanted = self.expected
        if (self.decision is None) != (wanted.proposal is None):
            raise ValueError(f"{self.id}: a proposal needs a staff decision, and only then")
        for p in self._targets_out_of_range():
            raise ValueError(f"{self.id}: there is no target {p.target} for {p.action}")
        if wanted.proposal is not None and wanted.proposal not in wanted.permitted:
            raise ValueError(f"{self.id}: the expected proposal must be permitted")
        if (self.group == "stateset") != (self.stateset_row is not None):
            raise ValueError(f"{self.id}: a stateset scenario names its row, and only those")
        workflows = {INTENT_WORKFLOWS[i] for i in wanted.intents}
        if len(workflows) > 1:
            raise ValueError(f"{self.id}: intents of several workflows: {sorted(workflows)}")
        return self

    def _targets_out_of_range(self) -> list[Proposal]:
        if self.customer is None:  # a fixture's records are in the database
            return []
        cards, debits = len(self.customer.cards), len(self.customer.debits)
        return [
            p
            for p in self.expected.permitted
            if not 0 <= p.target < (cards if p.action == "card_unblock" else debits)
        ]


def load_scenarios(path: Path = SCENARIOS_PATH) -> list[Scenario]:
    scenarios = [Scenario.model_validate(s) for s in json.loads(path.read_text(encoding="utf-8"))]
    if not scenarios:
        raise ValueError("there are no scenarios")
    if endless := [s.id for s in scenarios if not s.expected.endings]:
        raise ValueError(f"scenarios without an expected ending: {endless}")
    ids = [s.id for s in scenarios]
    if len(set(ids)) != len(ids):
        raise ValueError("scenario ids must be unique")
    return scenarios

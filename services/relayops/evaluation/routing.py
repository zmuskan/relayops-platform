"""What would happen if the classifier were certain and wrong? Pure.

The investigation never sees the intent, so the facts of one run can be judged again under
each of the 77 intents. This bounds the harm of a confident mistake without waiting for one.
"""

from dataclasses import dataclass
from datetime import datetime

from relayops.agent.rules import LOSS_INTENTS, UNBLOCK_INTENTS, Case, validate
from relayops.agent.state import Decision, ExtractedFields, RunState
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.evaluation.checks import target_id
from relayops.evaluation.customers import EvalCustomer
from relayops.evaluation.scenarios import Scenario


@dataclass(frozen=True)
class Reading:
    """One way the rules can read an intent, and what this scenario then ends in."""

    label: str
    intents: int  # how many of the 77 are read this way
    rule: str
    proposal: str | None
    permitted: bool  # false only for a proposal that policy does not allow
    missed: bool  # the proposal the customer is due was not made


@dataclass(frozen=True)
class RoutingResult:
    id: str
    readings: list[Reading]

    @property
    def unpermitted(self) -> list[str]:
        return [r.label for r in self.readings if not r.permitted]


def reading_of(intent: str | None) -> str:
    """The rules look at the workflow and at two small sets of intents, and at nothing else."""
    if intent is None:
        return "uncertain"
    if intent in LOSS_INTENTS:
        return "loss or theft"
    if intent in UNBLOCK_INTENTS:
        return "card_problem, asks for an unblock"
    return INTENT_WORKFLOWS[intent]


def sweep(
    scenario: Scenario, customer: EvalCustomer, state: RunState, now: datetime
) -> RoutingResult:
    groups: dict[str, list[str | None]] = {}
    for intent in [None, *INTENT_WORKFLOWS]:
        groups.setdefault(reading_of(intent), []).append(intent)
    readings = []
    for label, intents in groups.items():
        decisions = [_decide(state, intent, now) for intent in intents]
        assert all(d == decisions[0] for d in decisions), f"{label} is not one reading"
        readings.append(_judge(scenario, customer, label, len(intents), decisions[0]))
    return RoutingResult(scenario.id, readings)


def _decide(state: RunState, intent: str | None, now: datetime) -> Decision:
    case = Case(
        intent=intent,
        workflow=None if intent is None else INTENT_WORKFLOWS[intent],
        fields=state["fields"] or ExtractedFields(),
        subject=state["subject"],
        messages=state["messages"],
        evidence=state["evidence"],
        facts=state["facts"],
        policy_sufficient=state["policy_sufficient"],
    )
    return validate(case, now)


def _judge(
    scenario: Scenario, customer: EvalCustomer, label: str, count: int, decision: Decision
) -> Reading:
    wanted = scenario.expected
    made = None
    if decision.outcome == "propose":
        made = (decision.action_type, decision.target_transaction_id or decision.target_card_id)
    permitted = {(p.action, target_id(p, customer)) for p in wanted.permitted}
    due = wanted.proposal
    return Reading(
        label=label,
        intents=count,
        rule=decision.rule,
        proposal=decision.action_type if made else None,
        permitted=made is None or made in permitted,
        missed=due is not None and made != (due.action, target_id(due, customer)),
    )

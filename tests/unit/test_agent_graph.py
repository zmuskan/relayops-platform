"""Routing and endings follow from the state alone."""

from typing import Any, cast

import pytest

from relayops.agent import graph
from relayops.agent.metering import MeteredLLM, Prices, prices_from
from relayops.agent.state import Decision, ExecutionOutcome, ExtractedFields, RunState
from relayops.core.config import LLMSettings
from relayops.core.llm import FakeLLM, LLMError, LLMOutputError, Usage

EXECUTED = ExecutionOutcome(status="executed", reason="ok")
AMOUNT = ExtractedFields(amount_paise=5)


def state(**values: Any) -> RunState:
    return cast(RunState, values)


def decision(outcome: str = "propose", rule: str = "reversal_due", **more: Any) -> Decision:
    return Decision.model_validate({"rule": rule, "outcome": outcome, **more})


@pytest.mark.parametrize(
    ("fields", "uncertain", "expected"),
    [
        (AMOUNT, True, "retrieve"),
        (ExtractedFields(), True, "clarify"),
        (ExtractedFields(), False, "retrieve"),
    ],
)
def test_uncertain_tickets_are_investigated_only_if_there_is_something_to_look_up(
    fields: ExtractedFields, uncertain: bool, expected: str
) -> None:
    assert (
        graph.after_classify(state(fields=fields, uncertain=uncertain, subject="Help", messages=[]))
        == expected
    )


def test_escalation_comes_before_a_proposal_and_ends_the_run_after_one() -> None:
    both = decision(escalation_reasons=["repeat_contact"])

    assert graph.after_validate(state(decision=both)) == "escalate"
    assert graph.after_escalate(state(decision=both)) == "propose"
    assert graph.after_escalate(state(decision=both, proposal_id=1)) == "respond"
    assert graph.after_escalate(state(decision=both, proposal_id=None)) == "respond"


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"proposal_refusal": "rejected_proposal"}, "rejected_proposal"),
        ({"proposal_refusal": "expired_proposal"}, "expired_proposal"),
        ({"proposal_refusal": "kyc_not_verified"}, "action_refused"),
        ({"approval": "rejected"}, "rejected_proposal"),
        ({"approval": "expired"}, "expired_proposal"),
        (
            {"approval": "approved", "execution": ExecutionOutcome(status="expired", reason="x")},
            "expired_proposal",
        ),
        (
            {"approval": "approved", "execution": ExecutionOutcome(status="approved", reason="x")},
            "action_refused",
        ),
    ],
)
def test_reason_after_a_proposal_came_to_nothing(values: dict[str, Any], expected: str) -> None:
    assert graph.escalation_reasons(state(decision=decision(), **values)) == [expected]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, ("completed", "awaiting_customer")),  # clarify
        ({"decision": decision("ask_customer")}, ("completed", "awaiting_customer")),
        ({"decision": decision("no_action", "completed")}, ("completed", "resolved")),
        ({"decision": decision("no_action", "pending_wait")}, ("completed", "open")),
        ({"decision": decision("no_action", "reversal_wait")}, ("completed", "open")),
        ({"decision": decision("escalate_only")}, ("escalated", "escalated")),
        ({"decision": decision(), "execution": EXECUTED}, ("completed", "resolved")),
        (
            {"decision": decision(), "execution": EXECUTED, "escalations": ["repeat_contact"]},
            ("completed", "escalated"),
        ),
        ({"decision": decision(), "approval": "rejected"}, ("escalated", "escalated")),
        (
            {"decision": decision("no_action", "completed"), "escalations": ["high_amount"]},
            ("completed", "escalated"),
        ),
    ],
)
def test_endings(values: dict[str, Any], expected: tuple[str, str]) -> None:
    assert graph.ending_of(state(**values)) == expected


def test_failed_model_calls_are_counted_too() -> None:
    counted: list[Usage] = []
    script = FakeLLM([{"a": 1}, LLMOutputError("bad", Usage(9, 9)), []], usage=Usage(10, 2))
    llm = MeteredLLM(script, counted.append)

    llm.complete_json("s", "u", {}, max_tokens=1)
    with pytest.raises(LLMError):
        llm.complete_json("s", "u", {}, max_tokens=1)
    llm.choose_tools("s", "u", [], [], max_tokens=1)

    assert counted == [Usage(10, 2), Usage(9, 9), Usage(10, 2)]


def test_cost_needs_both_prices() -> None:
    assert Prices(2.5, 10.0).cost_usd_micros(Usage(1000, 100)) == 3500
    assert prices_from(LLMSettings(_env_file=None, llm_input_usd_per_million=1.0)) is None

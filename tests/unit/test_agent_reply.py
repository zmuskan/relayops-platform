"""What a customer is told."""

from datetime import datetime

import pytest

from relayops.agent import policies
from relayops.agent.reply import FINDINGS, interim_reply, outcome_text, rupees
from relayops.agent.state import (
    CardFact,
    Decision,
    ExecutionOutcome,
    Facts,
    RunState,
    TransactionFact,
)
from relayops.core.calendar import IST

PAYMENT = TransactionFact(
    transaction_id=5,
    account_id=1,
    amount_paise=850_000,
    rail="UPI",
    status="failed",
    merchant=None,
    posted=True,
    credited=False,
    created_at=datetime(2026, 11, 12, 20, 0, tzinfo=IST),
)
FACTS = Facts(
    kyc_status="verified",
    matches=[PAYMENT],
    contacts=[],
    cards=[CardFact(card_id=7, last4="4321", status="blocked", blocked_reason="x")],
    closed_proposals=[],
)
REVERSAL = Decision(
    rule="reversal_due", outcome="propose", action_type="reversal", target_transaction_id=5
)


def text(**state: object) -> str:
    return outcome_text(RunState(decision=REVERSAL, facts=FACTS, **state))  # type: ignore[typeddict-item]


@pytest.mark.parametrize(
    ("paise", "expected"),
    [(50_000, "₹500"), (850_000, "₹8,500"), (10_000_000, "₹1,00,000"), (149_950, "₹1,499.50")],
)
def test_rupees(paise: int, expected: str) -> None:
    assert rupees(paise) == expected


def test_only_an_execution_is_reported_as_done() -> None:
    done = text(execution=ExecutionOutcome(status="executed", reason="ok"))
    refused = text(
        execution=ExecutionOutcome(status="approved", reason="kyc_not_verified"),
        escalations=["action_refused"],
    )

    assert "₹8,500 on 12 November 2026" in done
    assert "The amount has been returned" in done
    assert "has been returned" not in refused
    assert "nothing has changed" in refused


def test_interim_reply_predicts_nothing() -> None:
    reply = interim_reply(REVERSAL, FACTS)

    assert "Nothing has changed yet" in reply
    assert "asked a colleague to approve" in reply


def test_every_rule_has_a_reply_and_a_policy() -> None:
    assert FINDINGS.keys() == policies.BASIS.keys()

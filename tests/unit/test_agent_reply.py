"""What a customer is told, and what a model may add to it."""

from datetime import datetime

import pytest

from relayops.agent import policies
from relayops.agent.reply import FINDINGS, explanation_problem, interim_reply, outcome_text, rupees
from relayops.agent.state import (
    CardFact,
    Decision,
    ExecutionOutcome,
    Facts,
    RunState,
    TransactionFact,
)
from relayops.core.calendar import IST
from relayops.rag.generate import Citation
from relayops.rag.retrieve import RetrievedChunk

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
CHUNK = RetrievedChunk(
    chunk_id="1",
    source_id="POL-FAILED-TRANSFER",
    version=1,
    section="Manual reversal proposal",
    content="A reversal may be proposed 2 business days after first contact.",
    score=1.0,
    rank=1,
)
CITED = [Citation("POL-FAILED-TRANSFER", 1, "Manual reversal proposal")]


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


def test_a_grounded_paragraph_may_be_added() -> None:
    explanation = "The policy allows a proposal 2 business days after the first contact."

    assert explanation_problem(explanation, CITED, "reply", [CHUNK]) is None


@pytest.mark.parametrize(
    ("explanation", "problem"),
    [
        (" ", "empty"),
        ("x" * 1201, "too_long"),
        ("We owe you ₹50,000 under this policy.", "unsupported_number"),
        ("Call 1800123456 for help.", "unsupported_number"),
        ("Read more at www.example.test", "link_or_contact"),
        ("Write to help@bank", "link_or_contact"),
        ("Please reply with your card number and PIN.", "credential_request"),
        ("The money arrives tomorrow.", "promised_time"),
        ("You get it within two days.", "unsupported_number"),
        ("It happens within a week.", "promised_time"),
        ("Your account is in order.", "not_impersonal"),
        ("Type the code.", "not_impersonal"),
        ("The m\u043eney is safe.", "unsupported_characters"),
        ("Your request will be approved.", "predicted_decision"),
        ("The money has already been refunded.", "claims_completion"),
        ("Your card is now active.", "claims_completion"),
        ("We have reversed the transfer.", "claims_completion"),
    ],
)
def test_unsafe_paragraphs_are_dropped(explanation: str, problem: str) -> None:
    assert explanation_problem(explanation, CITED, "reply", [CHUNK]) == problem


def test_citations_must_match_an_excerpt_exactly() -> None:
    wrong_version = [Citation("POL-FAILED-TRANSFER", 2, "Manual reversal proposal")]

    for cited in (None, [], wrong_version):
        assert explanation_problem("Fine.", cited, "reply", [CHUNK]) == "invalid_citation"

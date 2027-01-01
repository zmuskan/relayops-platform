"""QA edges for Phase 6: rules, reply text and reply filter."""
# ruff: noqa: E501

from datetime import datetime
from typing import Any

import pytest

from relayops.agent import reply
from relayops.agent.rules import duplicate_groups, reports_loss
from relayops.agent.state import TicketMessage, TransactionFact
from relayops.core.calendar import IST
from relayops.rag.generate import Citation
from relayops.rag.retrieve import RetrievedChunk
from tests.unit.test_agent_rules import decide, txn

NOW = datetime(2026, 11, 20, 10, 0, tzinfo=IST)


def _msg(body: str) -> list[TicketMessage]:
    return [TicketMessage(sender="customer", body=body, sent_at=NOW)]


@pytest.mark.parametrize(
    "body",
    [
        "Can someone check why my payment has failed?",
        "Can someone check if this has been refunded?",
        "Could someone see why it has not arrived?",
    ],
)
def test_asking_someone_to_look_is_not_a_fraud_report(body: str) -> None:
    assert not reports_loss("failed_transfer", "", _msg(body))


def test_a_upi_merchant_payment_is_not_called_a_card_payment() -> None:
    payment = TransactionFact(
        transaction_id=1, account_id=1, amount_paise=50_000, rail="UPI", status="failed",
        merchant="CityMart", posted=True, credited=False, created_at=NOW,
    )  # fmt: skip
    assert "card payment" not in reply._payment(payment)


def test_duplicate_window_is_inclusive_at_ten_minutes() -> None:
    def charge(n: int, second: int) -> TransactionFact:
        return TransactionFact(
            transaction_id=n, account_id=1, amount_paise=100, rail="CARD", status="completed",
            merchant="M", posted=True, credited=False,
            created_at=datetime.fromtimestamp(NOW.timestamp() + second, IST),
        )  # fmt: skip

    assert len(duplicate_groups([charge(1, 0), charge(2, 600)])) == 1
    assert duplicate_groups([charge(1, 0), charge(2, 601)]) == []


CHUNK = RetrievedChunk(
    chunk_id="1", source_id="POL-CARD", version=1, section="Wrong PIN attempts",
    content="Unblocking requires approval.", score=1.0, rank=1,
)  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [
        "Your card is working again.",
        "Your card works again.",
        "The money is back in your account.",
        "We have sent the money back to you.",
        "You can use your card now.",
        "Please let us know your PIN.",
        "What is your OTP?",
        "This should be sorted in a few days.",
    ],
)
def test_filter_drops_claims_credential_asks_and_relative_dates(text: str) -> None:
    problem = reply.explanation_problem(
        text, [Citation("POL-CARD", 1, "Wrong PIN attempts")], "We checked.", [CHUNK]
    )
    assert problem is not None


@pytest.mark.parametrize(
    ("kwargs", "match", "rule"),
    [
        ({}, {"status": "pending", "created_at": datetime(2026, 11, 19, 10, 0, tzinfo=IST)}, "pending_wait"),
        ({}, {"status": "pending", "created_at": datetime(2026, 11, 19, 9, 59, tzinfo=IST)}, "pending_overdue"),
        ({}, {"status": "pending", "rail": "NEFT", "created_at": datetime(2026, 11, 18, 23, 59, tzinfo=IST)}, "pending_wait"),
        ({}, {"status": "pending", "rail": "NEFT", "created_at": datetime(2026, 11, 17, 23, 59, tzinfo=IST)}, "pending_overdue"),
        ({"first_contact": datetime(2026, 11, 18, 23, 59, tzinfo=IST)}, {}, "reversal_due"),
        ({"first_contact": datetime(2026, 11, 19, 0, 1, tzinfo=IST)}, {"created_at": datetime(2026, 11, 13, 1, tzinfo=IST)}, "reversal_wait"),
        ({"first_contact": datetime(2026, 11, 19, 0, 1, tzinfo=IST)}, {"created_at": datetime(2026, 11, 12, 23, tzinfo=IST)}, "reversal_overdue"),
        # 120 / 121 IST calendar days before 20 November
        ({"workflow": "dispute", "first_contact": NOW}, {"status": "completed", "created_at": datetime(2026, 7, 23, 0, 1, tzinfo=IST)}, "dispute_review"),
        ({"workflow": "dispute", "first_contact": NOW}, {"status": "completed", "created_at": datetime(2026, 7, 22, 23, 59, tzinfo=IST)}, "dispute_too_late"),
    ],
)  # fmt: skip
def test_policy_boundaries(kwargs: dict[str, Any], match: dict[str, Any], rule: str) -> None:
    assert decide(txn(**match), **kwargs).rule == rule


@pytest.mark.parametrize(("paise", "high"), [(9_999_999, False), (10_000_000, True)])
def test_high_amount_boundary(paise: int, high: bool) -> None:
    reasons = decide(txn(amount_paise=paise)).escalation_reasons
    assert ("high_amount" in reasons) is high

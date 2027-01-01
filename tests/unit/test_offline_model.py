"""The model stand-in reads the scenario tickets and looks up the right records."""

import json
from typing import Any

import pytest

from relayops.agent.offline_model import extract, next_call
from relayops.core.llm import ToolCall, ToolExchange


def ticket(body: str) -> str:
    return f"<<<TICKET>>>\nSubject: x\n\n[customer, Friday 2026-11-20] {body}\n<<<END TICKET>>>"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("I transferred ₹8,500 last week.", {"amount_rupees": "8,500"}),
        (
            "My NEFT transfer of ₹75,000 on 11 November failed",
            {"amount_rupees": "75,000", "rail": "NEFT", "transfer_date": "2026-11-11"},
        ),
        ("Sent ₹3,200 on Wednesday", {"amount_rupees": "3,200", "transfer_date": "2026-11-18"}),
        (
            "I was charged twice at CityMart on Tuesday evening.",
            {"merchant": "CityMart", "transfer_date": "2026-11-17"},
        ),
        (
            "I don't recognise a ₹6,000 card payment from 12 August.",
            {"amount_rupees": "6,000", "rail": "CARD", "transfer_date": "2026-08-12"},
        ),
        ("My payment didn't go through", {}),
    ],
)
def test_extract(body: str, expected: dict[str, Any]) -> None:
    found = {k: v for k, v in extract(ticket(body)).items() if v is not None}

    assert found == expected | {"possible_loss": False}


def exchange(name: str, arguments: dict[str, Any], result: dict[str, Any]) -> ToolExchange:
    output = f"<<<TOOL RESULT>>>\n{json.dumps(result)}\n<<<END TOOL RESULT>>>"
    return ToolExchange(ToolCall("c", name, arguments), output)


def test_looks_up_profile_history_details_contacts_then_stops() -> None:
    request = '<<<DETAILS>>>\n{"amount_paise": 500}\n<<<END DETAILS>>>'
    entry = {
        "transaction_id": 9,
        "direction": "debit",
        "amount_paise": 500,
        "rail": "UPI",
        "merchant": None,
        "created_at": "2026-11-12T08:35:00Z",
    }
    results: dict[str, dict[str, Any]] = {
        "get_customer_profile": {"profile": {"accounts": [{"account_id": 3}]}},
        "get_transaction_history": {"transactions": [entry]},
        "get_transfer_details": {},
        "get_ticket_history": {},
    }
    done: list[ToolExchange] = []
    while call := next_call(request, done):
        done.append(exchange(*call, results[call[0]]))

    assert [e.call.name for e in done] == list(results)
    assert done[2].call.arguments == {"transaction_id": 9}

"""A stand-in for a language model: fixed rules, no network, no cost.

For demos without an API key and for end-to-end tests. It recognises plainly written details
and always makes the same kind of calls, so it says nothing about how a real model would do.
Runs made with it carry the model id `offline-rules`.
"""

import json
import re
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from relayops.core.calendar import IST
from relayops.core.llm import JsonReply, ToolCall, ToolExchange, ToolSpec, ToolTurn

OFFLINE_MODEL_ID = "offline-rules"

_MESSAGE = re.compile(r"^\[customer, \w+ (\d{4}-\d{2}-\d{2})\] ", re.M)
_AMOUNT = re.compile(r"₹\s?(\d[\d,]*(?:\.\d{1,2})?)")
_RAIL = re.compile(r"\b(UPI|IMPS|NEFT)\b")
_REFERENCE = re.compile(r"\bRLY\w+\b")
_MERCHANT = re.compile(r"\bat ([A-Z]\w+(?: [A-Z]\w+)*)")
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_DATE = re.compile(rf"\b(\d{{1,2}}) ({_MONTHS})\b")
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_WEEKDAY = re.compile(rf"\bon ({'|'.join(_WEEKDAYS)})\b")
_DETAILS = re.compile(r"<<<DETAILS>>>\n(.*?)\n<<<END DETAILS>>>", re.S)
_RESULT = re.compile(r"<<<TOOL RESULT>>>\n(.*)\n<<<END TOOL RESULT>>>", re.S)


def _last(pattern: re.Pattern[str], text: str) -> str | None:
    found = pattern.findall(text)
    return found[-1] if found else None


def _stated_day(text: str, sent: date) -> date | None:
    if fixed := _DATE.search(text):
        month = _MONTHS.split("|").index(fixed[2]) + 1
        try:
            day = date(sent.year, month, int(fixed[1]))
            return day if day <= sent else day.replace(year=sent.year - 1)
        except ValueError:
            return None
    if "yesterday" in text:
        return sent - timedelta(days=1)
    if named := _WEEKDAY.search(text):
        back = (sent.weekday() - _WEEKDAYS.index(named[1])) % 7 or 7
        return sent - timedelta(days=back)
    return None


def extract(ticket: str) -> dict[str, Any]:
    """Details of the newest customer message that states any, in EXTRACTION_SCHEMA's shape."""
    starts = list(_MESSAGE.finditer(ticket))
    text = ticket[starts[0].end() :] if starts else ticket
    sent = date.fromisoformat(starts[-1][1]) if starts else None
    rail = _last(_RAIL, text)
    day = _stated_day(text, sent) if sent else None
    return {
        "amount_rupees": _last(_AMOUNT, text),
        "transfer_date": day.isoformat() if day else None,
        "rail": rail or ("CARD" if "card payment" in text else None),
        "reference": _last(_REFERENCE, text),
        "merchant": _last(_MERCHANT, text),
        "prior_contacts_mentioned": 2 if "twice" in text and "contacted" in text else None,
    }


def _result_of(exchange: ToolExchange) -> dict[str, Any]:
    found = _RESULT.search(exchange.output)
    try:
        result = json.loads(found[1]) if found else {}
    except json.JSONDecodeError:  # cut off: too long to use
        return {}
    return result if isinstance(result, dict) else {}


def _fits(entry: dict[str, Any], stated: dict[str, Any]) -> bool:
    created = datetime.fromisoformat(entry["created_at"]).astimezone(IST).date().isoformat()
    return (
        entry["direction"] == "debit"
        and stated.get("amount_paise") in (None, entry["amount_paise"])
        and stated.get("rail") in (None, entry["rail"])
        and stated.get("transfer_date") in (None, created)
        and (stated.get("merchant") or "").lower() in (entry["merchant"] or "").lower()
    )


def next_call(request: str, exchanges: Sequence[ToolExchange]) -> tuple[str, dict[str, Any]] | None:
    """Profile, then each account's history until the payment is found, its details, contacts."""
    done = {(e.call.name, json.dumps(e.call.arguments)) for e in exchanges}

    def new(name: str, arguments: dict[str, Any]) -> bool:
        return (name, json.dumps(arguments)) not in done

    if new("get_customer_profile", {}):
        return "get_customer_profile", {}
    found = _DETAILS.search(request)
    stated = json.loads(found[1]) if found else {}
    if not {"amount_paise", "merchant", "transfer_date", "reference"} & stated.keys():
        return None
    for exchange in exchanges:
        for entry in _result_of(exchange).get("transactions", []):
            if _fits(entry, stated):  # newest first, so the later of two equal charges
                arguments = {"transaction_id": entry["transaction_id"]}
                if new("get_transfer_details", arguments):
                    return "get_transfer_details", arguments
                return ("get_ticket_history", {}) if new("get_ticket_history", {}) else None
    profile = _result_of(exchanges[0]).get("profile") or {}
    for account in profile.get("accounts", []):
        arguments = {"account_id": account["account_id"]}
        if new("get_transaction_history", arguments):
            return "get_transaction_history", arguments
    return None


class OfflineModel:
    """Implements LLMClient."""

    model_id = OFFLINE_MODEL_ID

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> JsonReply:
        if "explanation" in schema["properties"]:  # nothing to add to the code-written reply
            return JsonReply({"explanation": "", "citations": []})
        return JsonReply(extract(user))

    def choose_tools(
        self,
        system: str,
        user: str,
        tools: Sequence[ToolSpec],
        exchanges: Sequence[ToolExchange],
        *,
        max_tokens: int,
    ) -> ToolTurn:
        call = next_call(user, exchanges)
        if call is None:
            return ToolTurn([])
        return ToolTurn([ToolCall(f"offline-{len(exchanges) + 1}", *call)])

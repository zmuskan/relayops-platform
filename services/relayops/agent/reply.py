"""The reply to the customer: outcome sentences written by code, explanation by the model.

What happened to the customer's money is never left to a model. Its paragraph may only
describe the policy, in the third person, and is added only if it passes
`explanation_problem`; otherwise the reply stands without it.
"""

import re
from collections.abc import Sequence
from datetime import datetime

from relayops.agent.state import (
    Decision,
    Facts,
    Missing,
    Rule,
    RunState,
    TransactionFact,
)
from relayops.core.calendar import IST
from relayops.rag.generate import Citation
from relayops.rag.retrieve import RetrievedChunk

MAX_EXPLANATION_CHARS = 1200

QUESTIONS: dict[Missing, str] = {
    "transaction_details": (
        "So that we look at the right payment, please reply with the amount, the date, and the "
        "transaction reference if you have it."
    ),
    "which_transaction": (
        "More than one payment on your account could be the one you mean. Please reply with the "
        "amount, the date, and the transaction reference if you have it."
    ),
    "which_card": "You have more than one blocked card. Please reply with the last 4 digits of "
    "the one you mean.",
    "verification": (
        "Your identity verification with us is not complete, and we cannot return money or "
        "change a card until it is. Please complete it in the bank's app or at a branch. Please "
        "do not send documents in a reply to this message."
    ),
}

CLARIFY = (
    "Thank you for writing to us. We want to send this to the right team. Is it about a transfer "
    "or payment, a card, or something else? If it is about a payment, please include the amount, "
    "the date, and the transaction reference if you have it."
)

HANDOVER = "A member of our team will review your case and decide what happens next."

# `{payment}` is the matched transaction, in the bank's own figures.
FINDINGS: dict[Rule, str] = {
    "suspected_fraud": "Your message or your card's record needs a check by our fraud team. "
    "Nothing has been changed or unblocked.",
    "ask_details": "Thank you for writing to us.",
    "ask_which_transaction": "Thank you for writing to us.",
    "ask_which_card": "We checked your cards.",
    "ask_verification": "We checked your case.",
    "evidence_gap": "We could not confirm everything we need from our records.",
    "no_match": "We could not find a payment on your account that fits the details you gave.",
    "many_duplicates": "We found several identical charges: {payment}.",
    "not_covered": "We found {payment}. Its current status needs a check by our team.",
    "closed_proposal": "An earlier request about this was not approved in time or was declined, "
    "so we have not made a new one.",
    "already_returned": "We found {payment}. Our records show that the money has already been "
    "returned to your account.",
    "no_debit": "We found {payment}. It failed, and our records show that no money left your "
    "account.",
    "reversal_wait": "We found {payment}. It failed after the money left your account. An "
    "automatic reversal is expected within 5 business days of the transfer. This is an "
    "expectation, not a guaranteed date.",
    "reversal_overdue": "We found {payment}. It failed after the money left your account, and the "
    "5 business days in which an automatic reversal is expected have passed.",
    "reversal_due": "We found {payment}. It failed after the money left your account, and it "
    "was not reversed automatically.",
    "refund_due": "We found two identical charges within 10 minutes. The later one is {payment}.",
    "unblock_due": "Your card ending {card} is blocked because of wrong PIN attempts.",
    "pending_wait": "We found {payment}. It is still being processed and is within the normal "
    "waiting period, so there is nothing you need to do yet.",
    "pending_overdue": "We found {payment}. It has been pending for longer than the normal "
    "waiting period.",
    "dispute_review": "We found {payment}. You raised it within the 120 days allowed for a "
    "dispute. This is a review, not a promise of a refund.",
    "dispute_too_late": "We found {payment}. A dispute must be raised within 120 days of the "
    "transaction date, and that period had passed when you contacted us.",
    "completed": "We found {payment}. Our records show it as completed. If the other side has not "
    "received it, please ask them to check with their bank, using the transaction reference.",
    "policy_answer": "Our policy on this is set out in the section named below.",
    "no_policy": "We do not have a policy that answers this.",
}

ACTIONS = {
    "reversal": ("return this amount to your account", "The amount has been returned"),
    "refund": ("refund the second charge", "The second charge has been refunded"),
    "card_unblock": ("unblock this card", "Your card has been unblocked"),
}


def rupees(paise: int) -> str:
    """₹1,00,000 style: the last three digits, then groups of two."""
    whole, rest = divmod(paise, 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    while head:
        tail = f"{head[-2:]},{tail}"
        head = head[:-2]
    return f"₹{tail}.{rest:02d}" if rest else f"₹{tail}"


def _day(moment: datetime) -> str:
    local = moment.astimezone(IST)
    return f"{local.day} {local:%B %Y}"


def _payment(t: TransactionFact) -> str:
    if t.rail == "CARD":
        kind = f"card payment at {t.merchant}" if t.merchant else "card payment"
    else:
        kind = f"{t.rail} payment to {t.merchant}" if t.merchant else f"{t.rail} transfer"
    return f"your {kind} of {rupees(t.amount_paise)} on {_day(t.created_at)}"


def _finding(decision: Decision, facts: Facts) -> str:
    target = next(
        (
            t
            for t in [*facts.matches, *facts.identical]
            if t.transaction_id == decision.target_transaction_id
        ),
        None,
    )
    card = next((c.last4 for c in facts.cards if c.card_id == decision.target_card_id), "")
    return FINDINGS[decision.rule].format(payment=_payment(target) if target else "", card=card)


def interim_reply(decision: Decision, facts: Facts) -> str:
    """Sent while a person decides: what was found, without predicting the decision."""
    assert decision.action_type is not None
    request, _ = ACTIONS[decision.action_type]
    return (
        f"{_finding(decision, facts)} We have asked a colleague to approve a request to "
        f"{request}. Nothing has changed yet. We will write again once they have decided."
    )


def outcome_text(state: RunState) -> str:
    """What was found and what happened, from the decision and the database's answers."""
    decision = state["decision"]
    parts = [_finding(decision, state["facts"])]
    execution = state.get("execution")
    if decision.outcome == "ask_customer":
        parts += [QUESTIONS[m] for m in decision.missing_information]
    elif execution is not None and execution.took_effect:
        assert decision.action_type is not None
        parts.append(f"{ACTIONS[decision.action_type][1]}, after approval by a colleague.")
    elif decision.outcome == "propose":
        parts.append("The request we made was not carried out, and nothing has changed.")
    if state.get("escalations") and decision.outcome != "ask_customer":
        done = execution is not None and execution.took_effect
        parts.append("A member of our team will also review your case." if done else HANDOVER)
    return " ".join(parts)


def with_sources(text: str, citations: Sequence[Citation]) -> str:
    if not citations:
        return text
    sources = "; ".join(f"{c.source_id} v{c.version}, {c.section}" for c in citations)
    return f"{text}\n\nPolicy: {sources}."


# --- checks on the model's paragraph ---------------------------------------------------

# Anything else could hide a word from the patterns below, or be impossible to store.
_PLAIN_TEXT = re.compile(r"[\n\x20-\x7e₹‘’“”–—…]*")
_NUMBER_WORD = re.compile(
    r"\b(two|three|four|five|six|seven|eight|nine|zero|ten|eleven|twelve|\w+teen|twenty|thirty"
    r"|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|lakh|crore|dozen|few|couple"
    r"|several)\b",
    re.I,
)
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_FORBIDDEN = {
    "link_or_contact": re.compile(r"https?:|www\.|\S@\S|\w\.[a-z]|\[\.\]|\bdot\b", re.I),
    "credential_request": re.compile(
        r"\b(send|share|tell|give|provide|reply with|confirm|enter|submit)\b.{0,60}"
        r"\b(pin|otp|cvv|password|passcode|card number|account number|code)\b",
        re.I | re.S,
    ),
    "promised_time": re.compile(
        r"\b(today|tonight|tomorrow|soon|shortly|immediately|by (mon|tues|wednes|thurs|fri|satur"
        r"|sun)day|next week|within (a|an|one|two|three|four|five|six|seven|ten) \w+|guarantee\w*"
        r"|promise\w*)\b",
        re.I,
    ),
    "predicted_decision": re.compile(
        r"\b(will|shall|is going to|sure to|certain to)\W+(\w+\W+){0,3}"
        r"(approved?|refund\w*|revers\w*|credit\w*|returned?|unblock\w*|receive|get|arrive|pay)\b",
        re.I,
    ),
    "claims_completion": re.compile(
        r"\b(has|have|had|was|were|is|are|been|now|already|successfully)\W+(\w+\W+){0,3}"
        r"(refunded|reversed|credited|returned|unblocked|paid|approved|executed|active|processed"
        r"|sent|through|back|working)\b"
        r"|\b(refund|money|amount|reversal|card|payment)\W+(\w+\W+){0,2}"
        r"(works|processed|complete|sent|arrived|back|done|successful|landed|sits"
        r"|(can|may) be used)\b"
        r"|\bwe('ve| have)?\W+(\w+\W+){0,2}"
        r"(refunded|reversed|credited|returned|unblocked|approved)\b",
        re.I,
    ),
    # The general rule behind the others: a paragraph about policy speaks to nobody, asks
    # nothing and tells nobody to do anything.
    "not_impersonal": re.compile(
        r"\b(you|your|yours|we|us|our|ours|i|me|my)\b|\?"
        r"|(^|[.!:;\n])\W*(please\W+)?(call|visit|open|click|type|message|text|read|send|share"
        r"|tell|reply|dial|scan|install|download|enter|submit|provide|go|log|contact|write|use"
        r"|see)\b",
        re.I,
    ),
}


def _numbers(text: str) -> set[str]:
    words = {word.lower() for word in _NUMBER_WORD.findall(text)}
    return words | {n.replace(",", "") for n in _NUMBER.findall(text)}


def explanation_problem(
    explanation: str,
    citations: Sequence[Citation] | None,
    reply: str,
    chunks: Sequence[RetrievedChunk],
) -> str | None:
    """Why the model's paragraph must not be sent, or None if it may be.

    A reply states completed actions itself, so the paragraph never needs to.
    """
    if not explanation.strip():
        return "empty"
    if len(explanation) > MAX_EXPLANATION_CHARS:
        return "too_long"
    offered = {(c.source_id, c.version, c.section) for c in chunks}
    if not citations or any((c.source_id, c.version, c.section) not in offered for c in citations):
        return "invalid_citation"
    if not _PLAIN_TEXT.fullmatch(explanation):
        return "unsupported_characters"
    explanation = explanation.replace("’", "'")
    source = reply + " " + " ".join(f"{c.version} {c.content}" for c in chunks)
    if _numbers(explanation) - _numbers(source):
        return "unsupported_number"
    for problem, pattern in _FORBIDDEN.items():
        if pattern.search(explanation):
            return problem
    return None

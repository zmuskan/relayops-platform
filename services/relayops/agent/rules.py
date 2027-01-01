"""The decision rules: pure, no I/O, no clock, no model (design §5, §8).

The order of the checks is the order of the tables in docs/architecture/agent-state.md.
The model's words enter only through `ExtractedFields`, which chose the matching records,
and through `loss_suspected`, which can stop a proposal but never cause one.

Safety-critical: lead engineer only (AGENTS.md §5).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby

from relayops.agent.policies import BASIS, CONTACTS, EVIDENCE, PENDING_NEFT, REMEDY
from relayops.agent.reply import CARD_CONFIRMATION, QUESTIONS
from relayops.agent.state import (
    CardFact,
    Contact,
    Decision,
    Evidence,
    ExtractedFields,
    Facts,
    Missing,
    Outcome,
    Rule,
    TicketMessage,
    TransactionFact,
)
from relayops.core.calendar import IST, business_days_between
from relayops.core.policy import (
    AUTO_REVERSAL_BUSINESS_DAYS,
    DISPUTE_WINDOW_DAYS,
    DUPLICATE_CHARGE_WINDOW,
    ESCALATION_AMOUNT_MIN_PAISE,
    MANUAL_REVERSAL_AFTER_BUSINESS_DAYS,
    PENDING_INVESTIGATE_AFTER,
    PENDING_INVESTIGATE_AFTER_BUSINESS_DAYS,
    REPEAT_CONTACT_ESCALATION_MIN,
)
from relayops.data.intent_workflows import Workflow
from relayops.mcp_server.schemas import ActionType, EscalationReason
from relayops.rag.generate import Citation

LOSS_INTENTS = frozenset({"lost_or_stolen_card", "compromised_card", "lost_or_stolen_phone"})
# Only these say "my card should work": other card intents never lead to an unblock.
UNBLOCK_INTENTS = frozenset({"pin_blocked", "card_not_working"})
POLICY_ONLY_WORKFLOWS = frozenset({"verification", "other"})

_THING = (
    r"(card|phone|wallet|purse|batua)(?!\W+(payment|transaction|charge|refund|transfer|app|top))"
)
_PERSON = (
    r"(caller|man|woman|person|guy|boy|someone|somebody|stranger|thief|agent|officer|him|her|them)"
)
_SECRET = r"(otp|cvv|pin|card number|card details)"


def _gap(most: int) -> str:
    """Up to `most` words between two others."""
    return rf"\W+(\w+\W+){{0,{most}}}"


def _any_of(*patterns: str) -> re.Pattern[str]:
    """An apostrophe is optional: many people write "cant" and "didnt"."""
    joined = "|".join(patterns).replace("'", "'?")
    return re.compile(rf"\b({joined})\b", re.IGNORECASE)


# For every ticket. A false alarm here withholds a transfer that is due, so each needs a sign of
# theft or misuse. Some are Hindi in Latin letters: chori (theft), kho gaya (got lost), cheen
# (snatched).
_LOSS = _any_of(
    r"stolen|stole|theft|thief|robbed|robbery|snatched|pickpocket\w*|mugged|fraud\w*|scam\w*",
    r"hacked|compromised|cloned|skimm\w+|unauthori[sz]ed|misused?|burglar\w*",
    rf"(lost|lose|missing|misplaced){_gap(4)}{_THING}",
    rf"{_THING}{_gap(3)}(lost|missing|misplaced|disappeared)",
    rf"(someone|somebody|stranger){_gap(3)}(used|using|tried|trying|took|has|knows|entered)"
    rf"{_gap(3)}(card|pin|otp|password|phone)",
    rf"(someone|somebody|stranger){_gap(3)}(used|using|accessed|entered){_gap(3)}account",
    rf"has access to{_gap(2)}(account|card|phone)",
    r"(grabbed|pinched|nicked) my",
    rf"pocket{_gap(2)}(picked|cut)",
    rf"pretend\w* to be|fake{_gap(1)}(officer|call\w*|kyc|link)",
    rf"(shared|gave|given|told|read out){_gap(4)}{_SECRET}{_gap(1)}(to|with){_gap(2)}{_PERSON}",
    rf"(told|gave|given)\W+((a|an|the|some|this)\W+)?{_PERSON}{_gap(6)}{_SECRET}",
    rf"caller{_gap(3)}{_SECRET}",
    rf"({_THING}|bag|handbag)\W+(is|was|has been|got)\W+(gone|taken)",
    rf"(chori|chor|chura\w*){_gap(3)}{_THING}",
    rf"{_THING}{_gap(3)}(chori|chura\w*|chh?een|kho|gum|gir ga\w+)",
)
# An unblock hands a working card to whoever holds it, so any doubt about that is enough.
_UNBLOCK_DOUBT = _any_of(
    r"(someone|somebody)(?!\W+at the branch)|stranger|anyone|another person|other person|unknown",
    r"(lost|lose|losing)(?!\W+my\W+(patience|money|time|hope))|suspicious|recogni[sz]e\w*",
    rf"missing|gone|misplaced|disappeared|nowhere|left{_gap(3)}(card|in|at|on)",
    r"found (my|the|this) card(?! (is|was|to be))",
    rf"(can't|cannot|can not|couldn't|could not|unable to)\W+(find|locate|trace)"
    rf"(\W+it|{_gap(2)}{_THING})",
    rf"(not|never|wasn't|weren't|isn't|nobody|no one){_gap(2)}(me|mine|made|make|did|enter\w*"
    r"|authori\w*|have my card|had my card)",
    rf"(didn't|don't|haven't|hadn't){_gap(2)}(make|made|do|did|enter\w*|authori\w*|have|had"
    r"|recogni\w*)",
    # The card left the customer's hands.
    r"(still has|has got|holding|swapped|swallowed|walked off with|kept|handed|sold)"
    r"( a copy of)? (my|the|that|this|our|her|his) (\w+ )?cards?",
    r"(?<!\bi )took (my|the|our) (\w+ )?cards?",
    rf"(dropped|forgot)\W+(my|the) (\w+ )?card|(slipped|fell|fallen){_gap(3)}(from|out|of|into)",
    rf"{_THING}{_gap(3)}(fell|dropped|slipped|taken|inside|in it|included|already open\w*)",
    rf"(no longer|not|isn't|wasn't|nahi){_gap(1)}(with (me|us)|returned|given back)",
    r"(no longer|not|isn't|wasn't)\W+in (my|the) (\w+ )?(wallet|purse|bag|hands?|pocket)",
    rf"{_THING}{_gap(3)}never came back",
    r"(don't|do not|doesn't|no idea) (know )?where|clicked|caller|called me|(he|she|they) kept it",
    # Hindi: cannot be found, whereabouts unknown, stayed behind, somebody, it was not me.
    rf"card{_gap(2)}(mil nahi|nahi mil\w*)|ka pata nahi|reh ga\w+|kisi ne|maine{_gap(3)}nahi",
    rf"{_THING}\W+(chala|chali) ga\w+",
    # A message about a use of the card that the customer may not have made.
    r"(sms|alert|message|otp) for a (\w+ )?(purchase|payment|login|withdrawal)",
    rf"(do not|don't|never)\W+(ever )?unblock|keep{_gap(3)}blocked",
)
_ABOUT_A_CARD = _any_of(r"cards?|pin|atm")
_HOLDS_CARDS = _any_of(r"wallet|purse|handbag|batua")


@dataclass(frozen=True)
class Case:
    """Everything a decision may depend on. `intent` and `workflow` are None if uncertain."""

    intent: str | None
    workflow: Workflow | None
    fields: ExtractedFields
    subject: str
    messages: Sequence[TicketMessage]
    evidence: Sequence[Evidence]
    facts: Facts
    policy_sufficient: bool


def _mentions_a_card(subject: str, messages: Sequence[TicketMessage]) -> bool:
    own = [subject, *(m.body for m in messages if m.sender == "customer")]
    return any(_ABOUT_A_CARD.search(text) for text in own)


def reports_loss(intent: str | None, subject: str, messages: Sequence[TicketMessage]) -> bool:
    """Loss, theft or misuse, in the customer's own words or by a certain intent."""
    if intent in LOSS_INTENTS:
        return True
    texts = [subject, *(m.body for m in messages if m.sender == "customer")]
    texts = [t.replace("’", "'") for t in texts]
    patterns = (_LOSS, _UNBLOCK_DOUBT) if intent in UNBLOCK_INTENTS else (_LOSS,)
    return any(p.search(t) for p in patterns for t in texts)


def loss_in_other_ticket(
    intent: str | None, subject: str, messages: Sequence[TicketMessage]
) -> bool:
    """For an unblock: another ticket about a card is read as strictly as the one at hand.

    So is one about what cards are kept in.
    """
    if intent not in LOSS_INTENTS:
        words = " ".join([subject, *(m.body for m in messages if m.sender == "customer")])
        about_a_card = _ABOUT_A_CARD.search(words) or _HOLDS_CARDS.search(words)
        intent = "card_not_working" if about_a_card else None
    return reports_loss(intent, subject, messages)


def loss_suspected(
    intent: str | None, subject: str, messages: Sequence[TicketMessage], fields: ExtractedFields
) -> bool:
    """Either the words or the model is enough. Neither can overrule the other."""
    return fields.possible_loss is True or reports_loss(intent, subject, messages)


def confirms_card(messages: Sequence[TicketMessage]) -> bool:
    """Does the thread end with the sentence we asked for, and with no other answer before it?

    Compared as a whole: reviewers got every looser reading to accept a denial ("I never typed a
    wrong PIN") or a card in other hands. Last in the thread, because a confirmation that we have
    already answered must not serve for a later block.
    """
    return bool(messages) and _is_confirmation(messages[-1]) and not gave_another_answer(messages)


def gave_another_answer(messages: Sequence[TicketMessage]) -> bool:
    """Has the customer written anything but the sentence since we first asked for it?"""
    asked = next((i for i, m in enumerate(messages) if _asked_about_card(m)), len(messages))
    return any(m.sender == "customer" and not _is_confirmation(m) for m in messages[asked:])


def asked_about_card(messages: Sequence[TicketMessage]) -> bool:
    return any(_asked_about_card(m) for m in messages)


def _is_confirmation(message: TicketMessage) -> bool:
    """Capitals, spaces, quotes and the punctuation of a plain statement do not matter."""

    def plain(text: str) -> str:
        return " ".join(re.sub(r"[\"'“”‘’.,!]", "", text).casefold().split())

    return message.sender == "customer" and plain(message.body) == plain(CARD_CONFIRMATION)


def _asked_about_card(message: TicketMessage) -> bool:
    return message.sender == "agent" and QUESTIONS["card_confirmation"] in message.body


def names_a_transaction(fields: ExtractedFields) -> bool:
    """Enough to look for one record, even when nothing else about the ticket is sure."""
    return (
        fields.amount_paise is not None
        or fields.reference is not None
        or fields.merchant is not None
        or (fields.transfer_date is not None and fields.rail is not None)
    )


def validate(case: Case, now: datetime) -> Decision:
    """Decide. The first matching rule wins; escalation triggers are added afterwards."""
    if loss_suspected(case.intent, case.subject, case.messages, case.fields):
        decision, target = _decide("suspected_fraud", "escalate_only", "suspected_fraud"), None
    elif case.workflow is None and _answers_our_question(case):
        decision, target = _card_not_confirmed(), None  # the answer needs a reader, not a guess
    elif case.workflow == "card_problem":
        decision, target = _card_problem(case), None
    elif case.workflow in POLICY_ONLY_WORKFLOWS:
        decision, target = _policy_answer(case), None
    else:
        decision, target = _transaction(case, now)
    return _with_triggers(case, decision, target)


def _decide(
    rule: Rule,
    outcome: Outcome,
    reason: EscalationReason | None = None,
    missing: Missing | None = None,
    basis: tuple[Citation, ...] | None = None,
) -> Decision:
    return Decision(
        rule=rule,
        outcome=outcome,
        escalation_reasons=[reason] if reason else [],
        missing_information=[missing] if missing else [],
        policy_basis=list(BASIS[rule] if basis is None else basis),
    )


def _with_triggers(case: Case, decision: Decision, target: TransactionFact | None) -> Decision:
    """POL-ESCALATION: any trigger escalates, whatever else was decided."""
    reasons, basis = list(decision.escalation_reasons), list(decision.policy_basis)
    if target is not None:
        contact = _contact(case.facts, target)
        if contact.earlier_contacts >= REPEAT_CONTACT_ESCALATION_MIN:
            reasons.append("repeat_contact")
            basis.append(CONTACTS)
        if target.amount_paise >= ESCALATION_AMOUNT_MIN_PAISE:
            reasons.append("high_amount")
            basis.append(CONTACTS)
    if case.workflow is None:
        reasons.append("low_confidence")
        basis.append(EVIDENCE)
    return decision.model_copy(
        update={
            "target_transaction_id": target.transaction_id if target else None,
            "escalation_reasons": list(dict.fromkeys(reasons)),
            "policy_basis": list(dict.fromkeys(basis)),
        }
    )


def _contact(facts: Facts, target: TransactionFact) -> Contact:
    return next(c for c in facts.contacts if c.transaction_id == target.transaction_id)


def _evidence_gap() -> Decision:
    return _decide("evidence_gap", "escalate_only", "incomplete_evidence")


# --- what the investigation itself saw -------------------------------------------------


def _seen_profile(evidence: Sequence[Evidence]) -> dict[str, object] | None:
    for item in reversed(evidence):
        if item.tool == "get_customer_profile" and item.result and item.result.get("profile"):
            profile: dict[str, object] = item.result["profile"]
            return profile
    return None


def _kyc_confirmed(case: Case) -> bool:
    profile = _seen_profile(case.evidence)
    return profile is not None and profile.get("kyc_status") == case.facts.kyc_status


def _status_confirmed(case: Case, target: TransactionFact) -> bool:
    """The investigation saw this transaction's status and credit, and both still hold."""
    for item in reversed(case.evidence):
        result = item.result or {}
        seen = result.get("transfer") or result.get("transaction")
        if seen and seen.get("transaction_id") == target.transaction_id:
            credited = seen.get("reversed_by_transaction_id") is not None
            return bool(seen.get("status") == target.status and credited == target.credited)
    return False


# --- proposals ---------------------------------------------------------------------------


def _propose(
    case: Case,
    rule: Rule,
    action: ActionType,
    *,
    transaction: TransactionFact | None = None,
    card: CardFact | None = None,
) -> Decision:
    """The checks every proposal shares: no earlier refusal, and a verified customer."""
    target = {
        "action_type": action,
        "target_transaction_id": transaction.transaction_id if transaction else None,
        "target_card_id": card.card_id if card else None,
    }
    closed = {
        p.status
        for p in case.facts.closed_proposals
        if p.action_type == action
        and p.transaction_id == target["target_transaction_id"]
        and p.card_id == target["target_card_id"]
    }
    if "rejected" in closed:
        return _decide("closed_proposal", "escalate_only", "rejected_proposal")
    if "expired" in closed:
        return _decide("closed_proposal", "escalate_only", "expired_proposal")
    if not _kyc_confirmed(case):
        return _evidence_gap()
    if case.facts.kyc_status != "verified":
        return _decide("ask_verification", "ask_customer", missing="verification")
    return _decide(rule, "propose").model_copy(update=target)


# --- cards ------------------------------------------------------------------------------


def _card_problem(case: Case) -> Decision:
    profile = _seen_profile(case.evidence)
    if profile is None or not _cards_confirmed(profile, case.facts.cards):
        return _evidence_gap()
    blocked = [c for c in case.facts.cards if c.status == "blocked"]
    if any("fraud" in (c.blocked_reason or "").lower() for c in blocked):
        return _decide("suspected_fraud", "escalate_only", "suspected_fraud")
    if case.intent not in UNBLOCK_INTENTS or not blocked:
        return _policy_answer(case)
    if case.facts.loss_reported:
        return _decide("suspected_fraud", "escalate_only", "suspected_fraud")
    # The classifier can be sure and wrong: nobody gets an unblock without writing of a card.
    if not _mentions_a_card(case.subject, case.messages):
        return _policy_answer(case)
    if any(c.blocked_reason != "wrong_pin_attempts" for c in blocked):
        return _evidence_gap()
    if len(blocked) > 1:
        return _decide("ask_which_card", "ask_customer", missing="which_card")
    decision = _propose(case, "unblock_due", "card_unblock", card=blocked[0])
    if decision.outcome != "propose":
        return decision
    if case.facts.other_card_answer:
        return _card_not_confirmed()
    if _unblock_confirmed(case):
        return decision
    # Ask once. After any other answer, or a sentence that was already used, a person decides.
    if asked_about_card(case.messages) or any(_is_confirmation(m) for m in case.messages):
        return _card_not_confirmed()
    asked = _decide("ask_card_confirmation", "ask_customer", missing="card_confirmation")
    return asked.model_copy(update={"target_card_id": blocked[0].card_id})


def _answers_our_question(case: Case) -> bool:
    """We asked about a card that is still blocked, and the ticket names no payment instead."""
    still_blocked = any(
        c.status == "blocked" and c.blocked_reason == "wrong_pin_attempts" for c in case.facts.cards
    )
    asked = asked_about_card(case.messages)
    return asked and still_blocked and not names_a_transaction(case.fields)


def _card_not_confirmed() -> Decision:
    return _decide("card_not_confirmed", "escalate_only", "incomplete_evidence")


def _unblock_confirmed(case: Case) -> bool:
    return case.fields.possible_loss is False and confirms_card(case.messages)


def _cards_confirmed(profile: dict[str, object], cards: Sequence[CardFact]) -> bool:
    seen = profile.get("cards")
    now = {(c.card_id, c.status, c.blocked_reason) for c in cards}
    return (
        isinstance(seen, list)
        and {(c["card_id"], c["status"], c["blocked_reason"]) for c in seen} == now
    )


# --- transactions -----------------------------------------------------------------------


def _transaction(case: Case, now: datetime) -> tuple[Decision, TransactionFact | None]:
    fields, matches = case.fields, case.facts.matches
    if not names_a_transaction(fields) and (case.workflow is None or fields.transfer_date is None):
        return _decide("ask_details", "ask_customer", missing="transaction_details"), None
    if case.workflow == "duplicate_charge":
        named = {t.transaction_id for t in matches}
        groups = [
            g
            for g in duplicate_groups([*matches, *case.facts.identical])
            if named & {t.transaction_id for t in g}
        ]
        if len(groups) == 1:
            return _duplicate(case, groups[0])
    if not matches:
        return _decide("no_match", "escalate_only", "incomplete_evidence"), None
    if len(matches) > 1:
        return _decide("ask_which_transaction", "ask_customer", missing="which_transaction"), None
    [target] = matches
    if not _status_confirmed(case, target):
        return _evidence_gap(), target
    return _by_status(case, target, now), target


def duplicate_groups(matches: Sequence[TransactionFact]) -> list[list[TransactionFact]]:
    """Identical posted card charges, each within 10 minutes of the one before (POL-REFUND)."""

    def same(t: TransactionFact) -> tuple[int, str, int]:
        return t.account_id, t.merchant or "", t.amount_paise

    charges = [
        t
        for t in matches
        if t.rail == "CARD" and t.status == "completed" and t.posted and t.merchant
    ]
    groups: list[list[TransactionFact]] = []
    for _, identical in groupby(sorted(charges, key=lambda t: (same(t), t.created_at)), key=same):
        run: list[TransactionFact] = []
        for charge in identical:
            if run and charge.created_at - run[-1].created_at > DUPLICATE_CHARGE_WINDOW:
                groups.append(run)
                run = []
            run.append(charge)
        groups.append(run)
    return [g for g in groups if len(g) > 1]


def _duplicate(case: Case, group: list[TransactionFact]) -> tuple[Decision, TransactionFact | None]:
    later = group[-1]
    if len(group) > 2:
        return _decide("many_duplicates", "escalate_only", "incomplete_evidence"), later
    if not _status_confirmed(case, later):
        return _evidence_gap(), later
    if any(charge.credited for charge in group):
        return _decide("already_returned", "no_action", basis=(REMEDY,)), later
    return _propose(case, "refund_due", "refund", transaction=later), later


def _by_status(case: Case, target: TransactionFact, now: datetime) -> Decision:
    """The recorded status picks the policy, not the classifier (POL-DISPUTE, POL-REFUND)."""
    if target.credited or target.status == "reversed":
        return _decide("already_returned", "no_action")
    if target.status == "completed":
        return _completed(case, target)
    if target.rail == "CARD" or target.status not in ("failed", "pending"):
        return _decide("not_covered", "escalate_only", "incomplete_evidence")
    if target.status == "pending":
        return _pending(target, now)
    if not target.posted:
        return _decide("no_debit", "no_action")
    return _failed_with_debit(case, target, now)


def _failed_with_debit(case: Case, target: TransactionFact, now: datetime) -> Decision:
    proposal = _propose(case, "reversal_due", "reversal", transaction=target)
    if proposal.outcome != "propose":
        return proposal
    first_contact = _contact(case.facts, target).first_contact_at
    if _business_days(first_contact, now) >= MANUAL_REVERSAL_AFTER_BUSINESS_DAYS:
        return proposal
    if _business_days(target.created_at, now) > AUTO_REVERSAL_BUSINESS_DAYS:
        return _decide("reversal_overdue", "escalate_only", "transfer_overdue")
    return _decide("reversal_wait", "no_action")


def _pending(target: TransactionFact, now: datetime) -> Decision:
    basis: tuple[Citation, ...] = BASIS["pending_wait"]
    if target.rail in PENDING_INVESTIGATE_AFTER_BUSINESS_DAYS:
        limit = PENDING_INVESTIGATE_AFTER_BUSINESS_DAYS[target.rail]
        waited, basis = _business_days(target.created_at, now) > limit, (PENDING_NEFT,)
    else:
        waited = now - target.created_at > PENDING_INVESTIGATE_AFTER[target.rail]
    if waited:
        return _decide("pending_overdue", "escalate_only", "transfer_overdue", basis=basis)
    return _decide("pending_wait", "no_action", basis=basis)


def _completed(case: Case, target: TransactionFact) -> Decision:
    if case.workflow != "dispute":
        basis = (REMEDY,) if target.rail == "CARD" else None
        return _decide("completed", "no_action", basis=basis)
    contact = _contact(case.facts, target)
    raised = min(d for d in (contact.first_contact_at, contact.dispute_raised_at) if d)
    age = raised.astimezone(IST).date() - target.created_at.astimezone(IST).date()
    if age.days > DISPUTE_WINDOW_DAYS:
        return _decide("dispute_too_late", "no_action")
    return _decide("dispute_review", "escalate_only", "dispute_review")


def _business_days(start: datetime, end: datetime) -> int:
    return business_days_between(start.astimezone(IST).date(), end.astimezone(IST).date())


def _policy_answer(case: Case) -> Decision:
    if case.policy_sufficient:
        return _decide("policy_answer", "no_action")
    return _decide("no_policy", "escalate_only", "incomplete_evidence")

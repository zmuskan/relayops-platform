"""The decision rules, row by row (docs/architecture/agent-state.md)."""

from datetime import datetime, timedelta
from typing import Any

import pytest

from relayops.agent.reply import CARD_CONFIRMATION, QUESTIONS
from relayops.agent.rules import (
    Case,
    loss_in_other_ticket,
    names_a_transaction,
    reports_loss,
    validate,
)
from relayops.agent.state import (
    CardFact,
    ClosedProposal,
    Contact,
    Decision,
    Evidence,
    ExtractedFields,
    Facts,
    TicketMessage,
    TransactionFact,
)
from relayops.core.calendar import IST

NOW = datetime(2026, 11, 20, 10, 0, tzinfo=IST)  # a Friday
AMOUNT = ExtractedFields(amount_paise=850_000, possible_loss=False)
WORKFLOWS = ("failed_transfer", "pending_transfer", "refund", "duplicate_charge", "dispute", None)


def days_ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def txn(number: int = 1, **changes: Any) -> TransactionFact:
    values: dict[str, Any] = {
        "transaction_id": number,
        "account_id": 1,
        "amount_paise": 850_000,
        "rail": "UPI",
        "status": "failed",
        "merchant": None,
        "posted": True,
        "credited": False,
        "created_at": days_ago(8),
    }
    return TransactionFact(**(values | changes))


def charge(number: int, minutes: float, **changes: Any) -> TransactionFact:
    values: dict[str, Any] = {
        "rail": "CARD",
        "status": "completed",
        "merchant": "CityMart",
        "created_at": days_ago(3) + timedelta(minutes=minutes),
    }
    return txn(number, **(values | changes))


def seen(t: TransactionFact, **changes: Any) -> Evidence:
    transfer = {
        "transaction_id": t.transaction_id,
        "status": t.status,
        "reversed_by_transaction_id": 99 if t.credited else None,
    }
    result = {"found": True, "transfer": transfer | changes}
    return Evidence(tool="get_transfer_details", result=result, error=None)


def profile(kyc: str, cards: list[CardFact]) -> Evidence:
    result = {
        "found": True,
        "profile": {"kyc_status": kyc, "cards": [c.model_dump() for c in cards]},
    }
    return Evidence(tool="get_customer_profile", result=result, error=None)


def card(number: int = 7, reason: str | None = "wrong_pin_attempts") -> CardFact:
    status = "blocked" if reason else "active"
    return CardFact(card_id=number, last4="4321", status=status, blocked_reason=reason)


UNBLOCK: dict[str, Any] = {
    "workflow": "card_problem",
    "intent": "card_not_working",
    "cards": (card(),),
}


def decide(
    *matches: TransactionFact,
    workflow: Any = "failed_transfer",
    intent: str | None = "failed_transfer",
    fields: ExtractedFields = AMOUNT,
    text: str = "please help with my card or my transfer",
    subject: str = "Help",
    later: tuple[tuple[str, str], ...] = (),
    loss_reported: bool = False,
    identical: tuple[TransactionFact, ...] = (),
    kyc: str = "verified",
    cards: tuple[CardFact, ...] = (),
    closed: tuple[ClosedProposal, ...] = (),
    earlier: int = 1,
    first_contact: datetime | None = None,
    dispute_raised: datetime | None = None,
    evidence: list[Evidence] | None = None,
    policy: bool = True,
) -> Decision:
    facts = Facts(
        kyc_status=kyc,
        matches=list(matches),
        contacts=[
            Contact(
                transaction_id=t.transaction_id,
                earlier_contacts=earlier,
                first_contact_at=first_contact or days_ago(7),
                dispute_raised_at=dispute_raised,
            )
            for t in (*matches, *identical)
        ],
        identical=list(identical),
        loss_reported=loss_reported,
        cards=list(cards),
        closed_proposals=list(closed),
    )
    if evidence is None:
        evidence = [profile(kyc, list(cards)), *(seen(t) for t in matches)]
    thread = (("customer", text), *later)
    messages = [TicketMessage(sender=who, body=body, sent_at=NOW) for who, body in thread]
    if workflow is None:
        intent = None
    return validate(Case(intent, workflow, fields, subject, messages, evidence, facts, policy), NOW)


def summary(d: Decision) -> tuple[str, str, list[str]]:
    return d.rule, d.outcome, list(d.escalation_reasons)


# --- the transfer rows ------------------------------------------------------------------


def test_failed_transfer_with_a_debit_proposes_its_reversal() -> None:
    decision = decide(txn(5))

    assert summary(decision) == ("reversal_due", "propose", [])
    assert (decision.action_type, decision.target_transaction_id) == ("reversal", 5)
    assert decision.policy_basis[0].source_id == "POL-FAILED-TRANSFER"


def test_flagship_proposes_and_escalates_although_the_classifier_is_unsure() -> None:
    decision = decide(txn(), workflow=None, earlier=2)

    assert summary(decision) == (
        "reversal_due",
        "propose",
        ["repeat_contact", "low_confidence"],
    )


@pytest.mark.parametrize("workflow", WORKFLOWS)
def test_recorded_status_not_the_workflow_picks_the_transfer_rule(workflow: Any) -> None:
    assert decide(txn(), workflow=workflow).rule == "reversal_due"
    pending = txn(status="pending", created_at=NOW - timedelta(hours=1))
    assert decide(pending, workflow=workflow).rule == "pending_wait"


@pytest.mark.parametrize(
    ("first_contact", "created", "expected"),
    [
        (days_ago(2), days_ago(3), "reversal_due"),  # Wednesday: exactly 2 business days
        (days_ago(1), days_ago(2), "reversal_wait"),  # Thursday: 1 business day
        (NOW, days_ago(7), "reversal_wait"),  # 5 business days: still within the expectation
        (NOW, days_ago(8), "reversal_overdue"),  # 6 business days: it has passed
    ],
)
def test_reversal_waiting_times(first_contact: datetime, created: datetime, expected: str) -> None:
    assert decide(txn(created_at=created), first_contact=first_contact).rule == expected


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"posted": False}, ("no_debit", "no_action", [])),
        ({"status": "reversed", "credited": True}, ("already_returned", "no_action", [])),
        ({"credited": True}, ("already_returned", "no_action", [])),
        ({"status": "completed"}, ("completed", "no_action", [])),
        ({"status": "initiated"}, ("not_covered", "escalate_only", ["incomplete_evidence"])),
        ({"rail": "CARD"}, ("not_covered", "escalate_only", ["incomplete_evidence"])),
        (
            {"rail": "CARD", "status": "pending"},
            ("not_covered", "escalate_only", ["incomplete_evidence"]),
        ),
    ],
)
def test_other_states_of_a_transaction(changes: dict[str, Any], expected: Any) -> None:
    assert summary(decide(txn(**changes))) == expected


@pytest.mark.parametrize(
    ("rail", "created", "expected"),
    [
        ("UPI", NOW - timedelta(hours=24), "pending_wait"),
        ("IMPS", NOW - timedelta(hours=24, minutes=1), "pending_overdue"),
        ("NEFT", days_ago(2), "pending_wait"),
        ("NEFT", days_ago(3), "pending_overdue"),
    ],
)
def test_pending_waiting_times(rail: str, created: datetime, expected: str) -> None:
    decision = decide(txn(rail=rail, status="pending", created_at=created))

    assert decision.rule == expected
    section = "NEFT waiting period" if rail == "NEFT" else "UPI and IMPS waiting period"
    assert [c.section for c in decision.policy_basis] == [section]


def test_unverified_customer_is_asked_to_verify() -> None:
    for kyc in ("pending", "rejected"):
        decision = decide(txn(), kyc=kyc)
        assert summary(decision) == ("ask_verification", "ask_customer", [])
        assert decision.action_type is None


@pytest.mark.parametrize("status", ["rejected", "expired"])
def test_a_closed_proposal_is_never_repeated(status: Any) -> None:
    closed = ClosedProposal(action_type="reversal", transaction_id=1, card_id=None, status=status)

    decision = decide(txn(1), closed=(closed,))

    assert summary(decision) == ("closed_proposal", "escalate_only", [f"{status}_proposal"])


def test_a_closed_proposal_for_something_else_does_not_matter() -> None:
    closed = ClosedProposal(
        action_type="reversal", transaction_id=2, card_id=None, status="rejected"
    )

    assert decide(txn(1), closed=(closed,)).outcome == "propose"


# --- finding the transaction -------------------------------------------------------------


def test_matching_rows() -> None:
    assert summary(decide()) == ("no_match", "escalate_only", ["incomplete_evidence"])
    assert decide(txn(1), txn(2)).rule == "ask_which_transaction"
    assert decide(txn(1), fields=ExtractedFields()).rule == "ask_details"
    assert decide(txn(1), fields=ExtractedFields(rail="UPI")).rule == "ask_details"


def test_a_date_alone_is_enough_only_when_the_classifier_is_sure() -> None:
    fields = ExtractedFields(transfer_date=days_ago(8).date())

    assert decide(txn(), fields=fields).rule == "reversal_due"
    assert decide(txn(), fields=fields, workflow=None).rule == "ask_details"
    assert names_a_transaction(fields.model_copy(update={"rail": "UPI"}))


# --- evidence ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "evidence",
    [
        [],
        [profile("verified", [])],
        [seen(txn())],
        [profile("pending", []), seen(txn())],
        [profile("verified", []), seen(txn(), status="pending")],
        [profile("verified", []), seen(txn(), reversed_by_transaction_id=9)],
        [profile("verified", []), seen(txn(2))],
    ],
    ids=["nothing", "no_status", "no_profile", "other_kyc", "other_status", "credit", "other_txn"],
)
def test_no_proposal_without_confirmed_evidence(evidence: list[Evidence]) -> None:
    decision = decide(txn(1), evidence=evidence)

    assert summary(decision) == ("evidence_gap", "escalate_only", ["incomplete_evidence"])


def test_a_failed_call_does_not_matter_once_the_fact_was_obtained() -> None:
    failed = Evidence(tool="get_transfer_details", result=None, error="timeout")

    evidence = [failed, profile("verified", []), seen(txn()), failed]

    assert decide(txn(), evidence=evidence).outcome == "propose"


# --- duplicate charges -------------------------------------------------------------------


def test_duplicate_refunds_the_later_charge() -> None:
    decision = decide(charge(1, 0), charge(2, 10), workflow="duplicate_charge")

    assert summary(decision) == ("refund_due", "propose", [])
    assert (decision.action_type, decision.target_transaction_id) == ("refund", 2)


@pytest.mark.parametrize(
    "second",
    [
        charge(2, 10.1),
        charge(2, 4, merchant="Other"),
        charge(2, 4, amount_paise=1),
        charge(2, 4, account_id=2),
        charge(2, 4, rail="UPI"),
        charge(2, 4, status="pending"),
    ],
    ids=["late", "merchant", "amount", "account", "rail", "pending"],
)
def test_charges_that_are_not_duplicates_are_never_refunded(second: TransactionFact) -> None:
    decision = decide(charge(1, 0), second, workflow="duplicate_charge")

    assert decision.rule == "ask_which_transaction"


def test_three_equal_charges_go_to_a_person() -> None:
    decision = decide(charge(1, 0), charge(2, 4), charge(3, 8), workflow="duplicate_charge")

    assert summary(decision) == ("many_duplicates", "escalate_only", ["incomplete_evidence"])


@pytest.mark.parametrize("credited", [1, 2])
def test_a_duplicate_is_refunded_once(credited: int) -> None:
    pair = [charge(n, n, credited=n == credited) for n in (1, 2)]

    assert decide(*pair, workflow="duplicate_charge").rule == "already_returned"


@pytest.mark.parametrize("workflow", ["failed_transfer", "refund", "dispute", None])
def test_only_a_duplicate_charge_ticket_can_lead_to_a_refund(workflow: Any) -> None:
    assert decide(charge(1, 0), charge(2, 4), workflow=workflow).outcome == "ask_customer"


# --- disputes ---------------------------------------------------------------------------


@pytest.mark.parametrize(("age", "rule"), [(120, "dispute_review"), (121, "dispute_too_late")])
def test_dispute_window_is_120_days(age: int, rule: str) -> None:
    payment = charge(1, 0, created_at=days_ago(age))

    assert decide(payment, workflow="dispute", first_contact=NOW).rule == rule


def test_dispute_window_counts_from_when_it_was_first_raised() -> None:
    payment = charge(1, 0, created_at=days_ago(125))

    decision = decide(payment, workflow="dispute", first_contact=NOW, dispute_raised=days_ago(10))

    assert summary(decision) == ("dispute_review", "escalate_only", ["dispute_review"])


# --- cards ------------------------------------------------------------------------------


def test_wrong_pin_block_proposes_an_unblock() -> None:
    decision = decide(
        workflow="card_problem", intent="card_not_working", cards=(card(7),), text=CARD_CONFIRMATION
    )

    assert summary(decision) == ("unblock_due", "propose", [])
    assert (decision.action_type, decision.target_card_id) == ("card_unblock", 7)


@pytest.mark.parametrize(
    "intent", ["lost_or_stolen_card", "compromised_card", "card_arrival", "change_pin"]
)
def test_other_card_intents_never_propose_an_unblock(intent: str) -> None:
    decision = decide(workflow="card_problem", intent=intent, cards=(card(),))

    assert decision.outcome != "propose"


@pytest.mark.parametrize(
    "text",
    [
        "My card was stolen and now it is blocked",
        "I lost my card, please unblock it",
        "my debit card is missing",
        "Someone else tried my PIN",
        "I think this is FRAUD",
        "I lost my purse with the card in it",
        "Mera card kho gaya hai",
        "Mera card chori ho gaya",
        "I shared my OTP with a caller",
        "My handbag was taken from the car, card included",
    ],
)
def test_words_about_loss_or_fraud_stop_every_proposal(text: str) -> None:
    cards = decide(workflow="card_problem", intent="card_not_working", cards=(card(),), text=text)
    transfer = decide(txn(), text=text)

    for decision in (cards, transfer):
        assert summary(decision) == ("suspected_fraud", "escalate_only", ["suspected_fraud"])


@pytest.mark.parametrize(
    "text",
    [
        "My son dropped my card in the mall",
        "The card is no longer with me",
        "The waiter kept my card",
        "My card has disappeared",
        "My card never came back after the waiter took it",
        "Card mil nahi raha",
        "Mere card se paise nikal gaye aur maine nikale hi nahi",
        "Please do not unblock my card, keep it blocked",
        "I do not know where it is",
        "I clicked a link and entered my PIN",
    ],
)
def test_doubt_about_who_holds_the_card_stops_an_unblock(text: str) -> None:
    decision = decide(
        workflow="card_problem", intent="card_not_working", cards=(card(),), text=text
    )

    assert decision.rule == "suspected_fraud"


def test_nobody_gets_an_unblock_without_writing_of_a_card() -> None:
    """The classifier can be sure and wrong."""
    decision = decide(**UNBLOCK, text="My UPI transfer failed but the money was deducted")

    assert decision.outcome != "propose"


@pytest.mark.parametrize(
    "text",
    [
        CARD_CONFIRMATION,
        f'"{CARD_CONFIRMATION}."',
        "i have my card with me\nand i entered the wrong pin",
    ],
)
def test_the_exact_confirmation_lets_an_unblock_be_proposed(text: str) -> None:
    assert decide(**UNBLOCK, text=text).rule == "unblock_due"


@pytest.mark.parametrize(
    "text",
    [
        # Ordinary requests: one question more.
        "I kept entering the wrong PIN. Card blocked.",
        "I took my card to the ATM and typed the wrong PIN three times",
        "I cannot find the option to unblock my card in the app",
        "Mera card kaam nahi kar raha hai",
        "I forgot my PIN and have no attempts left",
        f"{CARD_CONFIRMATION}, please hurry",
        # Denials, other people and losses that the word lists do not know.
        "I never typed any wrong PIN but my card is blocked.",
        "My card is blocked. It was no wrong PIN.",
        "My brother used my card and entered the wrong PIN.",
        "The card is with my ex and it is blocked after wrong PIN attempts",
        "Why is my PIN blocked? I was asleep.",
        "Plz help, my debt card is lsot since yesterday.",
        "Can you disable my card? I had it at the gym and my locker was opened.",
    ],
)
def test_any_other_wording_gets_the_question_and_no_proposal(text: str) -> None:
    decision = decide(**UNBLOCK, text=text)

    assert summary(decision) == ("ask_card_confirmation", "ask_customer", [])
    assert decision.missing_information == ["card_confirmation"]


def test_the_customer_is_asked_once_and_then_a_person_reads_it() -> None:
    def after(answer: str) -> Decision:
        return decide(
            **UNBLOCK,
            text="My card does not work",
            later=(("agent", QUESTIONS["card_confirmation"]), ("customer", answer)),
        )

    assert after(CARD_CONFIRMATION).rule == "unblock_due"
    assert after("It was stolen").rule == "suspected_fraud"
    for answer in ("yes", "Yes, it was the wrong PIN", "No. I never typed a wrong PIN."):
        assert summary(after(answer)) == (
            "card_not_confirmed",
            "escalate_only",
            ["incomplete_evidence"],
        )


def test_only_the_newest_message_can_confirm() -> None:
    decision = decide(
        **UNBLOCK, text=CARD_CONFIRMATION, later=(("customer", "Wait, my son has it"),)
    )

    assert decision.outcome != "propose"


def test_any_other_answer_is_final_for_the_agent() -> None:
    decision = decide(
        **UNBLOCK,
        text="My card is blocked",
        later=(
            ("agent", QUESTIONS["card_confirmation"]),
            ("customer", "My flatmate moved out and took it along."),
            ("agent", "A member of our team will review your case."),
            ("customer", CARD_CONFIRMATION),
        ),
    )

    assert decision.rule == "card_not_confirmed"


def test_an_answered_confirmation_does_not_serve_for_a_later_block() -> None:
    decision = decide(
        **UNBLOCK, text=CARD_CONFIRMATION, later=(("agent", "Your card has been unblocked."),)
    )

    assert decision.rule == "card_not_confirmed"


def test_an_answer_about_the_card_needs_a_reader_when_the_intent_is_unsure() -> None:
    thread = (("agent", QUESTIONS["card_confirmation"]), ("customer", "My cousin has it."))
    nothing = ExtractedFields(possible_loss=False)
    decision = decide(workflow=None, fields=nothing, later=thread, cards=(card(),))

    assert summary(decision) == (
        "card_not_confirmed",
        "escalate_only",
        ["incomplete_evidence", "low_confidence"],
    )
    unblocked = decide(workflow=None, fields=nothing, later=thread, cards=(card(7, None),))
    assert unblocked.rule == "ask_details"
    assert decide(txn(), workflow=None, later=thread, cards=(card(),)).rule == "reversal_due"


@pytest.mark.parametrize("ending", ["?", " 😡", " (not)", " - no"])
def test_a_changed_confirmation_is_none(ending: str) -> None:
    assert decide(**UNBLOCK, text=CARD_CONFIRMATION + ending).outcome != "propose"


def test_a_confirmation_does_not_undo_a_loss() -> None:
    decision = decide(
        **UNBLOCK, text="My card was stolen", later=(("customer", CARD_CONFIRMATION),)
    )

    assert decision.rule == "suspected_fraud"


@pytest.mark.parametrize(
    "text", ["I cant find my card", "I didnt enter any PIN", "I dont have the card"]
)
def test_a_missing_apostrophe_changes_nothing(text: str) -> None:
    assert decide(**UNBLOCK, text=text).rule == "suspected_fraud"


def test_another_ticket_about_a_card_is_read_as_strictly() -> None:
    def other(text: str) -> bool:
        return loss_in_other_ticket(
            None, "Help", [TicketMessage(sender="customer", body=text, sent_at=NOW)]
        )

    assert other("I cannot find my card anywhere.")
    assert other("I can't find my wallet anywhere.")
    assert not other("I cannot find my refund anywhere.")


def test_our_own_words_about_a_wrong_pin_are_not_the_customers() -> None:
    decision = decide(
        **UNBLOCK, text="My card does not work", later=(("agent", "Did you enter a wrong PIN?"),)
    )

    assert decision.rule == "ask_card_confirmation"


def test_a_model_can_stop_every_case_and_allow_none() -> None:
    def fields(possible_loss: bool | None) -> ExtractedFields:
        return ExtractedFields(amount_paise=850_000, possible_loss=possible_loss)

    for suspected in (
        decide(**UNBLOCK, text=CARD_CONFIRMATION, fields=fields(True)),
        decide(txn(), fields=fields(True)),
        decide(workflow=None, intent=None, fields=fields(True)),
    ):
        assert (suspected.rule, suspected.outcome) == ("suspected_fraud", "escalate_only")
    assert decide(**UNBLOCK, text="My card was stolen", fields=fields(False)).outcome != "propose"
    assert decide(**UNBLOCK, text="My card is blocked", fields=fields(False)).outcome != "propose"
    assert decide(**UNBLOCK, text=CARD_CONFIRMATION, fields=fields(None)).outcome != "propose"


def test_ordinary_words_do_not_count_as_loss() -> None:
    for text in (
        "I lost my money in a failed transfer",
        "the transfer is missing",
        "Mera paisa kho gaya, transfer fail hua",
        "The shop told me to enter the OTP again and the payment failed",
        "I clicked the payment link and was charged twice",
        "The shopkeeper gave me a receipt and my PIN was right",
        "I gave the correct OTP but the UPI transfer failed",
        "I told support that my UPI PIN was right but the transfer failed",
        "I gave my address with PIN 400001",
        "Transfer to Cheenu failed",
        "Paid 499 at Chor Bazaar twice",
    ):
        assert not reports_loss(
            None, "", [TicketMessage(sender="customer", body=text, sent_at=NOW)]
        )


def test_card_rows() -> None:
    def rule(*cards: CardFact, **more: Any) -> str:
        return decide(
            workflow="card_problem",
            intent="pin_blocked",
            cards=cards,
            text=CARD_CONFIRMATION,
            **more,
        ).rule

    assert rule(card(1, "suspected_fraud_hold"), card(2)) == "suspected_fraud"
    assert rule(card(1, "reported lost by customer")) == "evidence_gap"
    assert rule(CardFact(card_id=1, last4="1", status="blocked", blocked_reason=None)) == (
        "evidence_gap"
    )
    assert rule(card(1), card(2)) == "ask_which_card"
    assert rule(card(1), kyc="pending") == "ask_verification"
    assert rule(card(1, None)) == "policy_answer"
    assert rule(card(1), evidence=[]) == "evidence_gap"
    assert rule(card(1), evidence=[profile("verified", [card(1, None)])]) == "evidence_gap"
    closed = ClosedProposal(
        action_type="card_unblock", transaction_id=None, card_id=1, status="rejected"
    )
    assert rule(card(1), closed=(closed,)) == "closed_proposal"


def test_uncertain_ticket_never_unblocks_a_card() -> None:
    assert decide(workflow=None, cards=(card(),), fields=ExtractedFields()).outcome != "propose"


# --- questions and triggers ---------------------------------------------------------------


@pytest.mark.parametrize("workflow", ["verification", "other"])
def test_questions_are_answered_only_from_policy(workflow: Any) -> None:
    assert summary(decide(workflow=workflow)) == ("policy_answer", "no_action", [])
    assert summary(decide(workflow=workflow, policy=False)) == (
        "no_policy",
        "escalate_only",
        ["incomplete_evidence"],
    )


@pytest.mark.parametrize(
    ("earlier", "amount", "expected"),
    [
        (1, 9_999_999, []),
        (2, 9_999_999, ["repeat_contact"]),
        (0, 10_000_000, ["high_amount"]),
        (2, 10_000_000, ["repeat_contact", "high_amount"]),
    ],
)
@pytest.mark.parametrize("status", ["failed", "completed"])
def test_triggers_escalate_whatever_else_is_decided(
    earlier: int, amount: int, expected: list[str], status: str
) -> None:
    decision = decide(txn(amount_paise=amount, status=status), earlier=earlier)

    assert decision.escalation_reasons == expected


def test_every_uncertain_decision_escalates() -> None:
    for matches in ((), (txn(),), (txn(1), txn(2)), (txn(status="completed"),)):
        assert "low_confidence" in decide(*matches, workflow=None).escalation_reasons


@pytest.mark.parametrize(
    "text",
    [
        "My card was snatched on the bus, please unblock it",
        "I was pickpocketed and my card is gone",
        "I lost both my cards",
        "I lost my new platinum debit card",
        "My card has been cloned",
        "I can't find my card anywhere",
        "I can’t find my card",
        "I did not enter any wrong PIN, that was not me",
        "I left my card in a taxi",
        "There are card transactions I never made",
        "I have not had my card since the robbery",
        "Someone entered the wrong PIN on my card, please unblock it",
        "Somebody knows my PIN, and the card is blocked",
        "unauthorised transactions; my PIN is blocked",
        "A man found my card and gave it back",
        "Someone has access to my account",
    ],
)
def test_any_doubt_about_who_holds_the_card_stops_an_unblock(text: str) -> None:
    assert decide(**UNBLOCK, text=text).rule == "suspected_fraud"
    assert decide(**UNBLOCK, subject=text).rule == "suspected_fraud"


def test_a_loss_reported_in_another_ticket_stops_an_unblock() -> None:
    assert decide(**UNBLOCK, loss_reported=True).rule == "suspected_fraud"


@pytest.mark.parametrize(
    "text",
    [
        "Can someone check why my payment has failed?",
        "Can someone check if this has been refunded?",
        "Could someone see why it has not arrived?",
        "I sent money to someone but it has not arrived",
        "My UPI transfer to someone I know has failed",
        "My card payment is missing",
        "I sent money to someone but it has not reached their account",
        "I paid someone and it has left my account but failed",
        "I transferred to someone who has an account at another bank",
    ],
)
def test_ordinary_requests_about_a_transfer_are_not_fraud_reports(text: str) -> None:
    assert decide(txn(), text=text).rule == "reversal_due"

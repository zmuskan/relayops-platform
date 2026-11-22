"""Named scenarios: the exact facts later phases rely on, and the policy arithmetic.

Each test pins one scenario's facts against FIXTURE_NOW so the agent's intended
outcome (design §8) cannot drift silently.
"""

import pytest

from relayops.core.calendar import business_days_between
from relayops.core.policy import (
    DISPUTE_WINDOW_DAYS,
    DUPLICATE_CHARGE_WINDOW,
    ESCALATION_AMOUNT_MIN_PAISE,
    MANUAL_REVERSAL_AFTER_BUSINESS_DAYS,
    PENDING_INVESTIGATE_AFTER,
    REPEAT_CONTACT_ESCALATION_MIN,
    SUPERSEDED_DISPUTE_WINDOW_DAYS,
    SUPERVISOR_APPROVAL_MIN_PAISE,
)
from relayops.data.fixtures import FIXTURE_NOW, FIXTURE_TODAY, Dataset, Ticket, build_population
from relayops.data.scenarios import SCENARIOS, add_scenarios

# Prior contacts per scenario: this number decides escalation (design §8), so pin it.
PRIOR_CONTACTS = {
    "example_failed_with_debit": 2,
    "failed_needs_reversal_high_value": 1,
    "unverified_account": 1,
}


@pytest.fixture(scope="module")
def ds() -> Dataset:
    return add_scenarios(build_population(customers=50))


class View:
    """Read helpers for one scenario customer."""

    def __init__(self, ds: Dataset, scenario: str) -> None:
        self.ds = ds
        self.customer = next(c for c in ds.customers if c.customer_code == SCENARIOS[scenario])
        self.accounts = [a for a in ds.accounts if a.customer_id == self.customer.id]
        account_ids = {a.id for a in self.accounts}
        self.transactions = [t for t in ds.transactions if t.account_id in account_ids]
        self.cards = [c for c in ds.cards if c.account_id in account_ids]
        self.tickets = sorted(
            (t for t in ds.tickets if t.customer_id == self.customer.id), key=lambda t: t.opened_at
        )

    @property
    def current(self) -> Ticket:
        (ticket,) = [t for t in self.tickets if t.status == "open"]
        return ticket

    @property
    def prior(self) -> list[Ticket]:
        return [t for t in self.tickets if t.status != "open"]

    def first_message(self, ticket_id: int) -> str:
        return min(
            (m for m in self.ds.ticket_messages if m.ticket_id == ticket_id),
            key=lambda m: m.sent_at,
        ).body


def test_scenario_codes_do_not_collide_with_population(ds: Dataset) -> None:
    codes = [c.customer_code for c in ds.customers]
    assert len(codes) == len(set(codes))
    assert sorted(SCENARIOS.values()) == [f"CUST-{n}" for n in range(9001, 9011)]


def test_ids_are_unique_after_adding_scenarios(ds: Dataset) -> None:
    for rows in (
        ds.customers,
        ds.accounts,
        ds.cards,
        ds.transactions,
        ds.tickets,
        ds.ticket_messages,
        ds.disputes,
    ):
        ids = [row.id for row in rows]
        assert len(ids) == len(set(ids))


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_every_scenario_has_one_open_current_ticket(ds: Dataset, scenario: str) -> None:
    view = View(ds, scenario)
    current = view.current

    assert current.transaction_id is None
    assert current.opened_at <= FIXTURE_NOW
    assert all(t.status == "awaiting_customer" and t.transaction_id for t in view.prior)


def test_example_ticket_text_exact(ds: Dataset) -> None:
    view = View(ds, "example_failed_with_debit")

    assert view.first_message(view.current.id) == (
        "I transferred ₹8,500 last week. The amount was deducted from my account, "
        "but the recipient hasn't received it. I've contacted support twice."
    )


def test_example_reversal_window_met(ds: Dataset) -> None:
    view = View(ds, "example_failed_with_debit")
    (txn,) = view.transactions

    assert (txn.rail, txn.direction, txn.amount_paise, txn.status) == (
        "UPI",
        "debit",
        850_000,
        "failed",
    )
    assert txn.posted_at is not None
    assert not any(t.reverses_transaction_id == txn.id for t in ds.transactions)
    assert len(view.prior) == 2
    assert all(t.transaction_id == txn.id for t in view.prior)
    first_contact = view.prior[0].opened_at.astimezone(FIXTURE_NOW.tzinfo).date()
    assert (
        business_days_between(first_contact, FIXTURE_TODAY) >= MANUAL_REVERSAL_AFTER_BUSINESS_DAYS
    )


def test_pending_is_inside_24h(ds: Dataset) -> None:
    (txn,) = View(ds, "pending_transfer").transactions

    assert (txn.rail, txn.status, txn.amount_paise) == ("IMPS", "pending", 1_200_000)
    assert FIXTURE_NOW - txn.created_at < PENDING_INVESTIGATE_AFTER["IMPS"]


def test_high_value_needs_supervisor(ds: Dataset) -> None:
    view = View(ds, "failed_needs_reversal_high_value")
    (txn,) = view.transactions

    assert txn.status == "failed" and txn.posted_at is not None
    assert txn.amount_paise >= SUPERVISOR_APPROVAL_MIN_PAISE
    first_contact = view.prior[0].opened_at.astimezone(FIXTURE_NOW.tzinfo).date()
    assert (
        business_days_between(first_contact, FIXTURE_TODAY) >= MANUAL_REVERSAL_AFTER_BUSINESS_DAYS
    )


def test_completed_customer_mistaken(ds: Dataset) -> None:
    (txn,) = View(ds, "completed_customer_mistaken").transactions

    assert (txn.status, txn.amount_paise) == ("completed", 320_000)


def test_duplicate_within_10_minutes(ds: Dataset) -> None:
    first, second = sorted(View(ds, "duplicate_charge").transactions, key=lambda t: t.created_at)

    assert first.merchant == second.merchant == "CityMart"
    assert first.amount_paise == second.amount_paise == 149_900
    assert second.created_at - first.created_at <= DUPLICATE_CHARGE_WINDOW


def test_card_blocked(ds: Dataset) -> None:
    (card,) = View(ds, "card_blocked").cards

    assert (card.status, card.blocked_reason) == ("blocked", "wrong_pin_attempts")


def _age_days(ds: Dataset, scenario: str) -> int:
    (txn,) = View(ds, scenario).transactions
    return (FIXTURE_TODAY - txn.created_at.astimezone(FIXTURE_NOW.tzinfo).date()).days


def test_dispute_eligible_only_under_v2(ds: Dataset) -> None:
    age = _age_days(ds, "dispute_eligible")

    assert SUPERSEDED_DISPUTE_WINDOW_DAYS < age <= DISPUTE_WINDOW_DAYS


def test_dispute_ineligible(ds: Dataset) -> None:
    assert _age_days(ds, "dispute_ineligible") > DISPUTE_WINDOW_DAYS


@pytest.mark.parametrize("scenario", ["dispute_eligible", "dispute_ineligible"])
def test_dispute_rows_are_open(ds: Dataset, scenario: str) -> None:
    (txn,) = View(ds, scenario).transactions
    (dispute,) = [d for d in ds.disputes if d.transaction_id == txn.id]

    assert dispute.status == "open"


def test_unverified_has_prior_contact_and_pending_kyc(ds: Dataset) -> None:
    view = View(ds, "unverified_account")
    (txn,) = view.transactions

    assert view.customer.kyc_status == "pending"
    assert txn.status == "failed" and txn.posted_at is not None
    first_contact = view.prior[0].opened_at.astimezone(FIXTURE_NOW.tzinfo).date()
    assert (
        business_days_between(first_contact, FIXTURE_TODAY) >= MANUAL_REVERSAL_AFTER_BUSINESS_DAYS
    )


def test_missing_information_is_ambiguous(ds: Dataset) -> None:
    view = View(ds, "missing_information")

    assert sorted(t.amount_paise for t in view.transactions) == [50_000, 75_000]
    assert "₹" not in view.first_message(view.current.id)


def test_scenarios_keep_balances_non_negative(ds: Dataset) -> None:
    for scenario in SCENARIOS:
        view = View(ds, scenario)
        for account in view.accounts:
            balance = account.opening_balance_paise
            for txn in view.transactions:
                if txn.account_id == account.id and txn.posted_at is not None:
                    balance += txn.amount_paise if txn.direction == "credit" else -txn.amount_paise
            assert balance >= 0


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_prior_contact_count_is_exact(ds: Dataset, scenario: str) -> None:
    assert len(View(ds, scenario).prior) == PRIOR_CONTACTS.get(scenario, 0)


def test_only_the_example_escalates_for_repeat_contact() -> None:
    repeaters = {s for s, n in PRIOR_CONTACTS.items() if n >= REPEAT_CONTACT_ESCALATION_MIN}
    assert repeaters == {"example_failed_with_debit"}


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_no_scenario_amount_triggers_amount_escalation(ds: Dataset, scenario: str) -> None:
    assert all(
        t.amount_paise < ESCALATION_AMOUNT_MIN_PAISE for t in View(ds, scenario).transactions
    )


def test_example_does_not_need_supervisor(ds: Dataset) -> None:
    (txn,) = View(ds, "example_failed_with_debit").transactions
    assert txn.amount_paise < SUPERVISOR_APPROVAL_MIN_PAISE


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_ticket_codes_are_fixed(ds: Dataset, scenario: str) -> None:
    view = View(ds, scenario)
    number = SCENARIOS[scenario].removeprefix("CUST-")
    expected = [f"TKT-{number}-{n}" for n in range(1, len(view.tickets) + 1)]
    assert [t.ticket_code for t in view.tickets] == expected

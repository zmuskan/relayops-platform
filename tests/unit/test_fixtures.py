"""Seeded fixture population: sizes, integrity rules and reproducibility."""

import dataclasses
from collections import defaultdict
from datetime import timedelta

import pytest

from relayops.core.calendar import IST
from relayops.data import fixtures
from relayops.data.fixtures import FIXTURE_NOW, Dataset, build_population, dataset_checksum
from relayops.db import tables

GOLDEN_CHECKSUM = "2736ab1cd7fe36b2d50d2a40c857177b237f33af44ea0ce74e3e1b656fa14077"

UPI_DAILY_LIMIT_PAISE = 10_000_000
IMPS_LIMIT_PAISE = 50_000_000


@pytest.fixture(scope="module")
def ds() -> Dataset:
    return build_population()


def test_population_sizes(ds: Dataset) -> None:
    assert len(ds.customers) == 1000
    assert 1000 <= len(ds.accounts) <= 2000
    assert len(ds.transactions) >= 5000
    assert len(ds.tickets) == 300
    assert len(ds.staff) == 6
    assert sum(s.role == "supervisor" for s in ds.staff) == 2
    assert [s.staff_code for s in ds.staff] == [f"STAFF-0{i}" for i in range(1, 7)]
    assert ds.customers[0].id == 1
    kyc = [c.kyc_status for c in ds.customers]
    assert (kyc.count("verified"), kyc.count("pending"), kyc.count("rejected")) == (900, 70, 30)


def test_at_least_20_reversal_pairs(ds: Dataset) -> None:
    by_id = {t.id: t for t in ds.transactions}
    reversals = [t for t in ds.transactions if t.reverses_transaction_id is not None]
    assert len(reversals) >= 20
    originals = [by_id[t.reverses_transaction_id] for t in reversals if t.reverses_transaction_id]
    assert len({o.id for o in originals}) == len(reversals)
    assert all(o.status == "reversed" and o.direction == "debit" for o in originals)
    assert sum(t.status == "reversed" for t in ds.transactions) == len(reversals)
    assert all(r.direction == "credit" and r.status == "completed" for r in reversals)
    assert all(r.posted_at is not None for r in reversals)


def test_all_foreign_keys_resolve(ds: Dataset) -> None:
    customers = {c.id for c in ds.customers}
    accounts = {a.id for a in ds.accounts}
    txns = {t.id for t in ds.transactions}
    tickets = {t.id for t in ds.tickets}
    assert all(a.customer_id in customers for a in ds.accounts)
    assert all(c.account_id in accounts for c in ds.cards)
    assert all(t.account_id in accounts for t in ds.transactions)
    assert all(
        t.reverses_transaction_id in txns for t in ds.transactions if t.reverses_transaction_id
    )
    assert all(t.customer_id in customers for t in ds.tickets)
    assert all(t.transaction_id in txns for t in ds.tickets if t.transaction_id)
    assert all(m.ticket_id in tickets for m in ds.ticket_messages)
    assert all(d.transaction_id in txns for d in ds.disputes)


def test_temporal_ordering(ds: Dataset) -> None:
    customers = {c.id: c for c in ds.customers}
    accounts = {a.id: a for a in ds.accounts}
    assert all(customers[a.customer_id].created_at <= a.opened_at for a in ds.accounts)
    assert all(accounts[c.account_id].opened_at <= c.issued_at for c in ds.cards)
    assert all(accounts[t.account_id].opened_at <= t.created_at for t in ds.transactions)
    assert all(t.created_at <= FIXTURE_NOW for t in ds.transactions)
    assert all(t.created_at >= FIXTURE_NOW - timedelta(days=180) for t in ds.transactions)
    assert all(t.posted_at is None or t.posted_at <= FIXTURE_NOW for t in ds.transactions)
    assert all(t.updated_at >= t.created_at for t in ds.transactions)
    tickets = {t.id: t for t in ds.tickets}
    assert all(m.sent_at >= tickets[m.ticket_id].opened_at for m in ds.ticket_messages)
    assert all(m.sent_at <= FIXTURE_NOW for m in ds.ticket_messages)


def test_transfer_limits_respected(ds: Dataset) -> None:
    owner = {a.id: a.customer_id for a in ds.accounts}
    upi_per_day: dict[tuple[int, object], int] = defaultdict(int)
    for t in ds.transactions:
        if t.rail == "IMPS":
            assert t.amount_paise <= IMPS_LIMIT_PAISE
        if t.rail == "UPI" and t.direction == "debit":
            upi_per_day[(owner[t.account_id], t.created_at.astimezone(IST).date())] += (
                t.amount_paise
            )
    assert max(upi_per_day.values()) <= UPI_DAILY_LIMIT_PAISE


def test_running_balance_never_negative(ds: Dataset) -> None:
    events: dict[int, list[tuple[object, int]]] = defaultdict(list)
    for t in ds.transactions:
        if t.posted_at is not None:
            delta = t.amount_paise if t.direction == "credit" else -t.amount_paise
            events[t.account_id].append((t.posted_at, delta))
    for account in ds.accounts:
        balance = account.opening_balance_paise
        for _, delta in sorted(events[account.id], key=lambda e: (e[0], e[1])):
            balance += delta
            assert balance >= 0


def test_posted_at_matches_status_rules(ds: Dataset) -> None:
    for t in ds.transactions:
        if t.status == "initiated":
            assert t.posted_at is None
        if t.status in ("completed", "reversed"):
            assert t.posted_at is not None


def test_background_has_no_failed_with_debit(ds: Dataset) -> None:
    failed_debits = [t for t in ds.transactions if t.status == "failed" and t.direction == "debit"]
    assert failed_debits
    assert all(t.posted_at is None for t in failed_debits)


def test_derived_identifiers_and_curated_values(ds: Dataset) -> None:
    c = ds.customers[41]
    assert c.customer_code == "CUST-0042" and c.email == "customer0042@example.test"
    t = ds.transactions[6]
    assert t.reference == f"RLY{t.id:010d}"
    assert all(t.merchant for t in ds.transactions if t.rail == "CARD")
    assert ds.accounts[0].account_number == f"5000{ds.accounts[0].id:08d}"


@pytest.mark.parametrize(
    ("cls", "table"),
    [
        (fixtures.Customer, tables.customers),
        (fixtures.Account, tables.accounts),
        (fixtures.Card, tables.cards),
        (fixtures.Transaction, tables.transactions),
        (fixtures.Ticket, tables.tickets),
        (fixtures.TicketMessage, tables.ticket_messages),
        (fixtures.Dispute, tables.disputes),
        (fixtures.Staff, tables.staff),
    ],
)
def test_dataclass_fields_match_tables(cls: type, table: object) -> None:
    fields = [f.name for f in dataclasses.fields(cls)]
    assert sorted(fields) == sorted(table.c.keys())  # type: ignore[attr-defined]


def test_different_seed_changes_checksum() -> None:
    a = dataset_checksum(build_population(seed=1, customers=50))
    b = dataset_checksum(build_population(seed=2, customers=50))
    assert a != b


def test_dataset_checksum_matches_golden(ds: Dataset) -> None:
    assert dataset_checksum(ds) == GOLDEN_CHECKSUM


def test_ticket_links_only_to_earlier_transactions() -> None:
    ds = build_population(customers=200)
    created = {t.id: t.created_at for t in ds.transactions}
    linked = [t for t in ds.tickets if t.transaction_id is not None]

    assert linked
    for ticket in linked:
        assert ticket.transaction_id is not None
        assert created[ticket.transaction_id] <= ticket.opened_at


def test_background_has_no_awaiting_approval_or_ineligible() -> None:
    ds = build_population(customers=200)

    assert all(t.status != "awaiting_approval" for t in ds.tickets)
    assert all(d.status != "ineligible" for d in ds.disputes)


def test_reversed_rows_are_posted_debits_with_later_credit() -> None:
    ds = build_population(customers=200)
    by_id = {t.id: t for t in ds.transactions}
    credits = [t for t in ds.transactions if t.reverses_transaction_id is not None]

    assert credits
    for credit in credits:
        assert credit.reverses_transaction_id is not None
        original = by_id[credit.reverses_transaction_id]
        assert (original.direction, original.status) == ("debit", "reversed")
        assert original.posted_at is not None
        assert credit.status == "completed" and credit.created_at > original.created_at
        assert credit.amount_paise == original.amount_paise
        assert credit.account_id == original.account_id

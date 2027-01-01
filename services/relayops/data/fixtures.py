"""Seeded generator for the fictional background population.

Everything derives from one `random.Random(seed)` and `FIXTURE_NOW`, so the same seed
always yields identical data. Field names match `relayops.db.tables` columns.
"""

import hashlib
import json
import random
from dataclasses import dataclass, fields, replace
from datetime import UTC, date, datetime, timedelta

from relayops.core.calendar import IST
from relayops.core.policy import UPI_DAILY_LIMIT_PAISE
from relayops.data.names import (
    COUNTERPARTIES_UPI_SUFFIX,
    FIRST_NAMES,
    LAST_NAMES,
    MERCHANTS,
)

FIXTURE_NOW = datetime(2026, 11, 20, 10, 0, tzinfo=IST)
FIXTURE_TODAY = FIXTURE_NOW.date()
FIXTURE_SEED = 20261120

HISTORY_DAYS = 180
REVERSAL_PAIRS = 30
DISPUTE_COUNT = 30
TICKETS_PER_CUSTOMER = 0.3


@dataclass(frozen=True)
class Customer:
    id: int
    customer_code: str
    full_name: str
    email: str
    phone: str
    kyc_status: str
    created_at: datetime


@dataclass(frozen=True)
class Account:
    id: int
    customer_id: int
    account_number: str
    account_type: str
    status: str
    opening_balance_paise: int
    opened_at: datetime


@dataclass(frozen=True)
class Card:
    id: int
    account_id: int
    last4: str
    status: str
    blocked_reason: str | None
    issued_at: datetime


@dataclass(frozen=True)
class Transaction:
    id: int
    account_id: int
    direction: str
    amount_paise: int
    rail: str
    status: str
    reference: str
    counterparty: str
    merchant: str | None
    reverses_transaction_id: int | None
    posted_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Ticket:
    id: int
    ticket_code: str
    customer_id: int
    transaction_id: int | None
    subject: str
    status: str
    intent_id: int | None
    intent_confidence: float | None
    opened_at: datetime
    first_response_due_at: datetime | None
    resolution_due_at: datetime | None
    assigned_staff_id: int | None


@dataclass(frozen=True)
class TicketMessage:
    id: int
    ticket_id: int
    sender: str
    body: str
    sent_at: datetime


@dataclass(frozen=True)
class Dispute:
    id: int
    transaction_id: int
    status: str
    raised_at: datetime


@dataclass(frozen=True)
class Staff:
    id: int
    staff_code: str
    full_name: str
    role: str


@dataclass(frozen=True)
class Dataset:
    """One tuple per table, in foreign-key load order."""

    customers: tuple[Customer, ...]
    accounts: tuple[Account, ...]
    cards: tuple[Card, ...]
    transactions: tuple[Transaction, ...]
    tickets: tuple[Ticket, ...]
    ticket_messages: tuple[TicketMessage, ...]
    disputes: tuple[Dispute, ...]
    staff: tuple[Staff, ...]


_RAILS = ("UPI", "IMPS", "NEFT", "CARD")
_RAIL_WEIGHTS = (60, 15, 10, 15)
# Upper bounds in paise; IMPS stays below the Rs 5,00,000 per-transfer limit.
_MAX_AMOUNT_PAISE = {"UPI": 2_000_000, "IMPS": 5_000_000, "NEFT": 5_000_000, "CARD": 1_500_000}
_MIN_AMOUNT_PAISE = 10_000
# No "awaiting_approval": that status needs a pending proposal, and proposals arrive in Phase 5.
_TICKET_STATUSES = ("open", "investigating", "awaiting_customer", "escalated", "resolved")
_TICKET_STATUS_WEIGHTS = (15, 10, 15, 5, 55)
# No "ineligible": background disputes are raised 1-10 days after the payment, always
# inside the 120-day window (design §8). Ineligibility is covered by a named scenario.
_DISPUTE_STATUSES = ("open", "eligible", "resolved")
_SUBJECTS = (
    "Money debited but transfer failed",
    "Payment stuck in pending",
    "Charged twice at a shop",
    "Card not working",
    "Refund not received",
    "KYC verification update",
    "Dispute a card payment",
    "Question about my statement",
)
_CUSTOMER_BODIES = (
    "Hello, I need help with this. Please check.",
    "Any update on this? It has been a few days.",
    "Thank you, that is clear.",
    "I still see the problem on my account.",
)
_AGENT_BODIES = (
    "Thanks for reaching out. We are looking into this.",
    "We have checked your account and need a little more time.",
    "Your request has been noted and is being processed.",
)
_STAFF_BODIES = ("Reviewed by the support team.", "Escalated for a supervisor decision.")


def _random_time(rng: random.Random, start: datetime, end: datetime) -> datetime:
    """Uniform second between start and end."""
    return start + timedelta(seconds=rng.randint(0, int((end - start).total_seconds())))


def _kyc_statuses(rng: random.Random, count: int) -> list[str]:
    """Exact 90/7/3 split, shuffled, so tests can assert counts."""
    verified = round(count * 0.90)
    pending = round(count * 0.07)
    statuses = ["verified"] * verified + ["pending"] * pending
    statuses += ["rejected"] * (count - verified - pending)
    rng.shuffle(statuses)
    return statuses


def _make_customers(rng: random.Random, count: int) -> tuple[Customer, ...]:
    kyc = _kyc_statuses(rng, count)
    customers = []
    for cid in range(1, count + 1):
        first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
        customers.append(
            Customer(
                id=cid,
                customer_code=f"CUST-{cid:04d}",
                full_name=f"{first} {last}",
                email=f"customer{cid:04d}@example.test",
                phone=f"+91{rng.randint(6_000_000_000, 9_999_999_999)}",
                kyc_status=kyc[cid - 1],
                created_at=FIXTURE_NOW - timedelta(days=rng.randint(200, 700)),
            )
        )
    return tuple(customers)


def _make_accounts(rng: random.Random, customers: tuple[Customer, ...]) -> tuple[Account, ...]:
    """Opening balance is 0 here; `_fund_accounts` sets it once transactions are known."""
    accounts: list[Account] = []
    for customer in customers:
        for _ in range(rng.randint(1, 2)):
            aid = len(accounts) + 1
            accounts.append(
                Account(
                    id=aid,
                    customer_id=customer.id,
                    account_number=f"5000{aid:08d}",
                    account_type=rng.choices(("savings", "current"), (85, 15))[0],
                    status=rng.choices(("active", "frozen", "closed"), (96, 3, 1))[0],
                    opening_balance_paise=0,
                    opened_at=customer.created_at + timedelta(days=rng.randint(0, 5)),
                )
            )
    return tuple(accounts)


def _make_cards(rng: random.Random, accounts: tuple[Account, ...]) -> tuple[Card, ...]:
    cards: list[Card] = []
    for account in accounts:
        if rng.random() < 0.5:
            continue
        status = rng.choices(("active", "blocked", "expired", "replaced"), (85, 5, 5, 5))[0]
        cards.append(
            Card(
                id=len(cards) + 1,
                account_id=account.id,
                last4=f"{rng.randint(0, 9999):04d}",
                status=status,
                blocked_reason="reported lost by customer" if status == "blocked" else None,
                issued_at=account.opened_at + timedelta(days=rng.randint(0, 30)),
            )
        )
    return tuple(cards)


def _counterparty(rng: random.Random, rail: str, merchant: str | None) -> str:
    if merchant is not None:
        return merchant
    first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
    if rail == "UPI":
        return f"{first.lower()}{rng.randint(10, 99)}{COUNTERPARTIES_UPI_SUFFIX}"
    return f"{first} {last}"


def _make_transaction(
    rng: random.Random, tid: int, account: Account, created_at: datetime
) -> Transaction:
    """One background transaction; failed and pending ones are never posted."""
    rail = rng.choices(_RAILS, _RAIL_WEIGHTS)[0]
    direction = "debit" if rng.random() < 0.7 else "credit"
    amount = rng.randint(_MIN_AMOUNT_PAISE, _MAX_AMOUNT_PAISE[rail])
    merchant = None
    if rail == "CARD" or (rail == "UPI" and rng.random() < 0.3):
        merchant = rng.choice(MERCHANTS)
    roll = rng.random()
    status = "completed" if roll < 0.93 else "pending" if roll < 0.96 else "failed"
    posted_at = None
    if status == "completed":
        posted_at = created_at + timedelta(minutes=rng.randint(0, 120))
    return Transaction(
        id=tid,
        account_id=account.id,
        direction=direction,
        amount_paise=amount,
        rail=rail,
        status=status,
        reference=f"RLY{tid:010d}",
        counterparty=_counterparty(rng, rail, merchant),
        merchant=merchant,
        reverses_transaction_id=None,
        posted_at=posted_at,
        created_at=created_at,
        updated_at=posted_at or created_at,
    )


def _fits_upi_limit(txn: Transaction, customer_id: int, spent: dict[tuple[int, date], int]) -> bool:
    """Track UPI debit spend per customer per IST day; refuse what would exceed the limit."""
    if txn.rail != "UPI" or txn.direction != "debit":
        return True
    key = (customer_id, txn.created_at.astimezone(IST).date())
    if spent.get(key, 0) + txn.amount_paise > UPI_DAILY_LIMIT_PAISE:
        return False
    spent[key] = spent.get(key, 0) + txn.amount_paise
    return True


def _make_base_transactions(rng: random.Random, accounts: tuple[Account, ...]) -> list[Transaction]:
    window_start = FIXTURE_NOW - timedelta(days=HISTORY_DAYS)
    window_end = FIXTURE_NOW - timedelta(days=1)
    upi_spent: dict[tuple[int, date], int] = {}
    transactions: list[Transaction] = []
    for account in accounts:
        start = max(account.opened_at, window_start)
        for _ in range(rng.randint(3, 9)):
            created_at = _random_time(rng, start, window_end)
            txn = _make_transaction(rng, len(transactions) + 1, account, created_at)
            if _fits_upi_limit(txn, account.customer_id, upi_spent):
                transactions.append(txn)
    return transactions


def _add_reversals(rng: random.Random, transactions: list[Transaction]) -> None:
    """Model some debits as failed-after-debit transfers that the bank later reversed.

    The final state is what design §7 allows: the original is `reversed` (posted, it left
    the account) and exactly one completed credit points at it. `failed -> reversed` is
    the only transition into `reversed`; the intermediate `failed` state isn't stored.
    """
    cutoff = FIXTURE_NOW - timedelta(days=6)
    eligible = [
        i
        for i, t in enumerate(transactions)
        if t.direction == "debit" and t.status == "completed" and t.created_at <= cutoff
    ]
    for index in rng.sample(eligible, min(REVERSAL_PAIRS, len(eligible))):
        original = transactions[index]
        when = original.created_at + timedelta(days=rng.randint(1, 3), minutes=rng.randint(0, 600))
        reversal_id = len(transactions) + 1
        transactions.append(
            replace(
                original,
                id=reversal_id,
                direction="credit",
                status="completed",
                reference=f"RLY{reversal_id:010d}",
                reverses_transaction_id=original.id,
                posted_at=when,
                created_at=when,
                updated_at=when,
            )
        )
        transactions[index] = replace(original, status="reversed", updated_at=when)


def _fund_accounts(
    rng: random.Random, accounts: tuple[Account, ...], transactions: list[Transaction]
) -> tuple[Account, ...]:
    """Opening balance covers the worst running deficit (debits first on ties) plus a buffer."""
    deltas: dict[int, list[tuple[datetime, int]]] = {a.id: [] for a in accounts}
    for t in transactions:
        if t.posted_at is not None:
            signed = t.amount_paise if t.direction == "credit" else -t.amount_paise
            deltas[t.account_id].append((t.posted_at, signed))
    funded = []
    for account in accounts:
        running = lowest = 0
        for _, signed in sorted(deltas[account.id]):
            running += signed
            lowest = min(lowest, running)
        buffer = rng.randint(1_000, 100_000) * 100
        funded.append(replace(account, opening_balance_paise=-lowest + buffer))
    return tuple(funded)


def _transactions_by_customer(
    customers: tuple[Customer, ...], accounts: tuple[Account, ...], transactions: list[Transaction]
) -> dict[int, list[Transaction]]:
    owner = {a.id: a.customer_id for a in accounts}
    by_customer: dict[int, list[Transaction]] = {c.id: [] for c in customers}
    for t in transactions:
        by_customer[owner[t.account_id]].append(t)
    return by_customer


def _make_tickets(
    rng: random.Random,
    customers: tuple[Customer, ...],
    txns: dict[int, list[Transaction]],
    count: int,
) -> tuple[Ticket, ...]:
    tickets: list[Ticket] = []
    start = FIXTURE_NOW - timedelta(days=120)
    for tid in range(1, count + 1):
        customer = rng.choice(customers)
        opened_at = _random_time(rng, start, FIXTURE_NOW - timedelta(days=6))
        # A ticket can only be about a transaction that already happened.
        own = [t.id for t in txns[customer.id] if t.created_at <= opened_at]
        tickets.append(
            Ticket(
                id=tid,
                ticket_code=f"TKT-{tid:05d}",
                customer_id=customer.id,
                transaction_id=rng.choice(own) if own and rng.random() < 0.5 else None,
                subject=rng.choice(_SUBJECTS),
                status=rng.choices(_TICKET_STATUSES, _TICKET_STATUS_WEIGHTS)[0],
                intent_id=None,
                intent_confidence=None,
                opened_at=opened_at,
                first_response_due_at=None,
                resolution_due_at=None,
                assigned_staff_id=None,
            )
        )
    return tuple(tickets)


def _message_body(rng: random.Random, sender: str) -> str:
    bodies = {"customer": _CUSTOMER_BODIES, "agent": _AGENT_BODIES, "staff": _STAFF_BODIES}
    return rng.choice(bodies[sender])


def _make_messages(rng: random.Random, tickets: tuple[Ticket, ...]) -> tuple[TicketMessage, ...]:
    messages: list[TicketMessage] = []
    for ticket in tickets:
        sent_at = ticket.opened_at
        for position in range(rng.randint(1, 4)):
            sender = "customer" if position % 2 == 0 else rng.choice(("agent", "staff"))
            messages.append(
                TicketMessage(
                    id=len(messages) + 1,
                    ticket_id=ticket.id,
                    sender=sender,
                    body=_message_body(rng, sender),
                    sent_at=sent_at,
                )
            )
            sent_at += timedelta(minutes=rng.randint(5, 1440))
    return tuple(messages)


def _make_disputes(rng: random.Random, transactions: list[Transaction]) -> tuple[Dispute, ...]:
    cutoff = FIXTURE_NOW - timedelta(days=12)
    eligible = [
        t
        for t in transactions
        if t.rail == "CARD"
        and t.direction == "debit"
        and t.status == "completed"
        and t.created_at <= cutoff
    ]
    chosen = rng.sample(eligible, min(DISPUTE_COUNT, len(eligible)))
    return tuple(
        Dispute(
            id=i,
            transaction_id=t.id,
            status=rng.choice(_DISPUTE_STATUSES),
            raised_at=t.created_at + timedelta(days=rng.randint(1, 10)),
        )
        for i, t in enumerate(chosen, start=1)
    )


def _make_staff(rng: random.Random) -> tuple[Staff, ...]:
    return tuple(
        Staff(
            id=i,
            staff_code=f"STAFF-{i:02d}",
            full_name=f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
            role="supervisor" if i > 4 else "agent",
        )
        for i in range(1, 7)
    )


def build_population(seed: int = FIXTURE_SEED, customers: int = 1000) -> Dataset:
    """Build the whole background population; the same seed gives identical data."""
    rng = random.Random(seed)
    people = _make_customers(rng, customers)
    accounts = _make_accounts(rng, people)
    cards = _make_cards(rng, accounts)
    transactions = _make_base_transactions(rng, accounts)
    _add_reversals(rng, transactions)
    funded = _fund_accounts(rng, accounts, transactions)
    txns = _transactions_by_customer(people, accounts, transactions)
    tickets = _make_tickets(rng, people, txns, round(customers * TICKETS_PER_CUSTOMER))
    return Dataset(
        customers=people,
        accounts=funded,
        cards=cards,
        transactions=tuple(transactions),
        tickets=tickets,
        ticket_messages=_make_messages(rng, tickets),
        disputes=_make_disputes(rng, transactions),
        staff=_make_staff(rng),
    )


def _jsonable(value: object) -> object:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    return value


def dataset_checksum(ds: Dataset) -> str:
    """SHA-256 over every row in table order, rows sorted by id, datetimes as UTC ISO."""
    digest = hashlib.sha256()
    for table_field in fields(ds):
        rows = sorted(getattr(ds, table_field.name), key=lambda row: row.id)
        for row in rows:
            values = [_jsonable(getattr(row, f.name)) for f in fields(row)]
            digest.update(json.dumps(values, separators=(",", ":")).encode())
            digest.update(b"\n")
        digest.update(f"--{table_field.name}--".encode())
    return digest.hexdigest()

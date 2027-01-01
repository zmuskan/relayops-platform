"""Hand-specified scenario customers added on top of the random population.

Each scenario fixes the exact facts a later phase depends on (amounts, statuses,
timestamps relative to FIXTURE_NOW, ticket text) so the agent's intended outcome under
the policies in design §8 is stable. tests/unit/test_scenarios.py pins every fact.

Safety-relevant (agent evaluation depends on it): lead engineer only.
"""

from collections.abc import Sized
from dataclasses import dataclass, field, replace
from datetime import datetime

from relayops.core.calendar import IST
from relayops.data.fixtures import (
    Account,
    Card,
    Customer,
    Dataset,
    Dispute,
    Ticket,
    TicketMessage,
    Transaction,
)

SCENARIOS: dict[str, str] = {
    "example_failed_with_debit": "CUST-9001",
    "pending_transfer": "CUST-9002",
    "failed_needs_reversal_high_value": "CUST-9003",
    "completed_customer_mistaken": "CUST-9004",
    "duplicate_charge": "CUST-9005",
    "card_blocked": "CUST-9006",
    "dispute_eligible": "CUST-9007",
    "dispute_ineligible": "CUST-9008",
    "unverified_account": "CUST-9009",
    "missing_information": "CUST-9010",
}

OPENING_BALANCE_PAISE = 20_000_000  # ₹2,00,000: enough for every scenario debit
CUSTOMER_SINCE = datetime(2025, 1, 15, 10, 0, tzinfo=IST)
ACCOUNT_OPENED = datetime(2025, 1, 20, 10, 0, tzinfo=IST)


def ist(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=IST)


@dataclass
class _Builder:
    """Appends rows with ids continuing after the existing dataset (holds id counters)."""

    ds: Dataset
    customers: list[Customer] = field(default_factory=list)
    accounts: list[Account] = field(default_factory=list)
    cards: list[Card] = field(default_factory=list)
    transactions: list[Transaction] = field(default_factory=list)
    tickets: list[Ticket] = field(default_factory=list)
    messages: list[TicketMessage] = field(default_factory=list)
    disputes: list[Dispute] = field(default_factory=list)

    def _next(self, existing: Sized, added: Sized) -> int:
        """Population ids are contiguous from 1, so the next id is the combined count + 1."""
        return len(existing) + len(added) + 1

    def customer(self, code: str, name: str, kyc: str = "verified") -> Account:
        number = int(code.removeprefix("CUST-"))
        customer = Customer(
            id=self._next(self.ds.customers, self.customers),
            customer_code=code,
            full_name=name,
            email=f"customer{number}@example.test",
            phone=f"9{number:09d}",
            kyc_status=kyc,
            created_at=CUSTOMER_SINCE,
        )
        self.customers.append(customer)
        account_id = self._next(self.ds.accounts, self.accounts)
        account = Account(
            id=account_id,
            customer_id=customer.id,
            account_number=f"5000{account_id:08d}",
            account_type="savings",
            status="active",
            opening_balance_paise=OPENING_BALANCE_PAISE,
            opened_at=ACCOUNT_OPENED,
        )
        self.accounts.append(account)
        return account

    def card(self, account: Account, status: str = "active", reason: str | None = None) -> Card:
        card_id = self._next(self.ds.cards, self.cards)
        card = Card(
            id=card_id,
            account_id=account.id,
            last4=f"{4000 + card_id % 6000:04d}",
            status=status,
            blocked_reason=reason,
            issued_at=ACCOUNT_OPENED,
        )
        self.cards.append(card)
        return card

    def debit(
        self,
        account: Account,
        rail: str,
        amount_paise: int,
        status: str,
        at: datetime,
        counterparty: str,
        merchant: str | None = None,
    ) -> Transaction:
        txn_id = self._next(self.ds.transactions, self.transactions)
        txn = Transaction(
            id=txn_id,
            account_id=account.id,
            direction="debit",
            amount_paise=amount_paise,
            rail=rail,
            status=status,
            reference=f"RLY{txn_id:010d}",
            counterparty=counterparty,
            merchant=merchant,
            reverses_transaction_id=None,
            posted_at=at,  # every scenario debit has left the account
            created_at=at,
            updated_at=at,
        )
        self.transactions.append(txn)
        return txn

    def ticket(
        self,
        account: Account,
        subject: str,
        body: str,
        at: datetime,
        prior_for: Transaction | None = None,
    ) -> Ticket:
        """A prior contact (linked, awaiting_customer) or the current open ticket.

        Codes are fixed (TKT-<customer number>-<n>) so evaluations can name tickets
        independently of how many background tickets the population has.
        """
        ticket_id = self._next(self.ds.tickets, self.tickets)
        customer_code = next(c.customer_code for c in self.customers if c.id == account.customer_id)
        sequence = 1 + sum(1 for t in self.tickets if t.customer_id == account.customer_id)
        ticket = Ticket(
            id=ticket_id,
            ticket_code=f"TKT-{customer_code.removeprefix('CUST-')}-{sequence}",
            customer_id=account.customer_id,
            transaction_id=prior_for.id if prior_for else None,
            subject=subject,
            status="awaiting_customer" if prior_for else "open",
            intent_id=None,
            intent_confidence=None,
            opened_at=at,
            first_response_due_at=None,
            resolution_due_at=None,
            assigned_staff_id=None,
        )
        self.tickets.append(ticket)
        self.messages.append(
            TicketMessage(
                id=self._next(self.ds.ticket_messages, self.messages),
                ticket_id=ticket.id,
                sender="customer",
                body=body,
                sent_at=at,
            )
        )
        return ticket

    def dispute(self, txn: Transaction, at: datetime) -> None:
        self.disputes.append(
            Dispute(
                id=self._next(self.ds.disputes, self.disputes),
                transaction_id=txn.id,
                status="open",
                raised_at=at,
            )
        )

    def build(self) -> Dataset:
        return replace(
            self.ds,
            customers=self.ds.customers + tuple(self.customers),
            accounts=self.ds.accounts + tuple(self.accounts),
            cards=self.ds.cards + tuple(self.cards),
            transactions=self.ds.transactions + tuple(self.transactions),
            tickets=self.ds.tickets + tuple(self.tickets),
            ticket_messages=self.ds.ticket_messages + tuple(self.messages),
            disputes=self.ds.disputes + tuple(self.disputes),
        )


def _example_failed_with_debit(b: _Builder) -> None:
    acct = b.customer("CUST-9001", "Asha Menon")
    txn = b.debit(acct, "UPI", 850_000, "failed", ist(2026, 11, 12, 14, 5), "ravi.k@okrelay")
    b.ticket(
        acct,
        "UPI transfer not received",
        "My ₹8,500 UPI transfer yesterday was debited but the recipient has not received it.",
        ist(2026, 11, 13, 11, 0),
        prior_for=txn,
    )
    b.ticket(
        acct,
        "Follow-up: ₹8,500 transfer",
        "Following up on my ₹8,500 transfer from Thursday. Still not received.",
        ist(2026, 11, 16, 9, 30),
        prior_for=txn,
    )
    b.ticket(
        acct,
        "Money deducted, transfer not received",
        "I transferred ₹8,500 last week. The amount was deducted from my account, "
        "but the recipient hasn't received it. I've contacted support twice.",
        ist(2026, 11, 20, 9, 15),
    )


def _pending_transfer(b: _Builder) -> None:
    acct = b.customer("CUST-9002", "Vikram Rao")
    b.debit(acct, "IMPS", 1_200_000, "pending", ist(2026, 11, 19, 18, 0), "Sunita Iyer")
    b.ticket(
        acct,
        "IMPS pending",
        "My IMPS of ₹12,000 from last evening still shows pending.",
        ist(2026, 11, 20, 8, 40),
    )


def _failed_high_value(b: _Builder) -> None:
    acct = b.customer("CUST-9003", "Farah Qureshi")
    txn = b.debit(acct, "NEFT", 7_500_000, "failed", ist(2026, 11, 11, 16, 20), "Anil Joshi")
    b.ticket(
        acct,
        "NEFT failed",
        "My NEFT of ₹75,000 failed but the money left my account.",
        ist(2026, 11, 13, 10, 0),
        prior_for=txn,
    )
    b.ticket(
        acct,
        "NEFT ₹75,000 still not returned",
        "My NEFT transfer of ₹75,000 on 11 November failed but the money was taken "
        "from my account. Please return it.",
        ist(2026, 11, 20, 9, 0),
    )


def _completed_customer_mistaken(b: _Builder) -> None:
    acct = b.customer("CUST-9004", "Rohan Das")
    b.debit(acct, "UPI", 320_000, "completed", ist(2026, 11, 18, 12, 10), "meera.n@okrelay")
    b.ticket(
        acct,
        "Transfer not received",
        "Sent ₹3,200 on Wednesday, my friend says nothing arrived.",
        ist(2026, 11, 20, 9, 45),
    )


def _duplicate_charge(b: _Builder) -> None:
    acct = b.customer("CUST-9005", "Kavita Shah")
    b.card(acct)
    for minute in (2, 6):
        b.debit(
            acct,
            "CARD",
            149_900,
            "completed",
            ist(2026, 11, 17, 19, minute),
            "CityMart",
            merchant="CityMart",
        )
    b.ticket(
        acct,
        "Charged twice",
        "I was charged twice at CityMart on Tuesday evening.",
        ist(2026, 11, 20, 8, 50),
    )


def _card_blocked(b: _Builder) -> None:
    acct = b.customer("CUST-9006", "Arjun Pillai")
    b.card(acct, status="blocked", reason="wrong_pin_attempts")
    b.ticket(acct, "Card not working", "My card stopped working today.", ist(2026, 11, 20, 8, 30))


def _dispute(b: _Builder, code: str, name: str, when: datetime, text: str) -> None:
    acct = b.customer(code, name)
    b.card(acct)
    txn = b.debit(
        acct, "CARD", 600_000, "completed", when, "Tamarind Table", merchant="Tamarind Table"
    )
    b.dispute(txn, ist(2026, 11, 20, 8, 0))
    b.ticket(acct, "Unrecognised card payment", text, ist(2026, 11, 20, 8, 5))


def _unverified_account(b: _Builder) -> None:
    acct = b.customer("CUST-9009", "Nisha Bose", kyc="pending")
    txn = b.debit(acct, "UPI", 200_000, "failed", ist(2026, 11, 10, 11, 0), "deepak.s@okrelay")
    b.ticket(
        acct,
        "UPI failed",
        "My ₹2,000 UPI transfer failed but the money was deducted.",
        ist(2026, 11, 12, 10, 0),
        prior_for=txn,
    )
    b.ticket(
        acct,
        "Still waiting for ₹2,000",
        "Still waiting for my ₹2,000 UPI transfer from 10 November to be returned.",
        ist(2026, 11, 20, 9, 30),
    )


def _missing_information(b: _Builder) -> None:
    acct = b.customer("CUST-9010", "Sanjay Kulkarni")
    b.debit(acct, "UPI", 50_000, "completed", ist(2026, 11, 18, 15, 0), "gita.r@okrelay")
    b.debit(acct, "UPI", 75_000, "completed", ist(2026, 11, 19, 12, 30), "omar.f@okrelay")
    b.ticket(
        acct,
        "Payment problem",
        "My payment didn't go through, please help.",
        ist(2026, 11, 20, 9, 50),
    )


def add_scenarios(ds: Dataset) -> Dataset:
    """Return `ds` with the ten scenario customers (CUST-9001..9010) appended."""
    b = _Builder(ds)
    _example_failed_with_debit(b)
    _pending_transfer(b)
    _failed_high_value(b)
    _completed_customer_mistaken(b)
    _duplicate_charge(b)
    _card_blocked(b)
    _dispute(
        b,
        "CUST-9007",
        "Meera Nair",
        ist(2026, 8, 12, 13, 0),
        "I don't recognise a ₹6,000 card payment from 12 August.",
    )
    _dispute(
        b,
        "CUST-9008",
        "Harish Gupta",
        ist(2026, 6, 1, 13, 0),
        "I don't recognise a ₹6,000 card payment from 1 June.",
    )
    _unverified_account(b)
    _missing_information(b)
    return b.build()

"""One committed customer for each attempt, so that attempts cannot influence each other.

Runs as the database owner, on the test database only: no runtime role may create customers.
"""

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import Connection, Engine, func, insert, select, update

from relayops.data.scenarios import ACCOUNT_OPENED, CUSTOMER_SINCE, OPENING_BALANCE_PAISE
from relayops.db.tables import (
    accounts,
    cards,
    customers,
    disputes,
    ticket_messages,
    tickets,
    transactions,
)
from relayops.evaluation.scenarios import CustomerSetup, Debit, Scenario, TicketText


@dataclass(frozen=True)
class EvalCustomer:
    """Ids are in the order of the fixture's or the scenario's own; credits are left out."""

    customer_id: int
    ticket_id: int  # the open one
    transaction_ids: list[int]
    card_ids: list[int]


def create_customer(owner: Engine, scenario: Scenario) -> EvalCustomer:
    if scenario.fixture is not None:
        made = copy_fixture(owner, scenario.fixture)
        if scenario.ticket is not None:
            _rewrite_ticket(owner, made.ticket_id, scenario.ticket)
        return made
    assert scenario.customer is not None and scenario.ticket is not None  # checked on loading
    with owner.begin() as conn:
        return _build(conn, scenario.customer, scenario.ticket)


def add_customer_message(owner: Engine, ticket_id: int, body: str) -> None:
    """After the newest message: agent messages carry the database's time, not the demo day."""
    with owner.begin() as conn:
        newest = conn.execute(
            select(func.max(ticket_messages.c.sent_at)).where(
                ticket_messages.c.ticket_id == ticket_id
            )
        ).scalar_one()
        conn.execute(
            insert(ticket_messages).values(
                ticket_id=ticket_id,
                sender="customer",
                body=body,
                sent_at=newest + timedelta(milliseconds=1),
            )
        )


def copy_fixture(owner: Engine, customer_code: str) -> EvalCustomer:
    tag = secrets.token_hex(6)
    with owner.begin() as conn:
        original = conn.execute(
            select(customers).where(customers.c.customer_code == customer_code)
        ).one()

        def copy(table: Any, condition: Any, **replacements: Any) -> dict[int, int]:
            ids: dict[int, int] = {}
            rows = conn.execute(select(table).where(condition).order_by(table.c.id))
            for row in rows.mappings().all():
                values = {k: v for k, v in row.items() if k != "id"}
                for name, new in replacements.items():
                    values[name] = new(row) if callable(new) else new
                ids[row["id"]] = _insert(conn, table, **values)
            return ids

        customer_id = copy(
            customers,
            customers.c.id == original.id,
            customer_code=f"CUST-T{tag}",
            email=f"{tag}@example.test",
        )[original.id]
        account_ids = copy(
            accounts,
            accounts.c.customer_id == original.id,
            customer_id=customer_id,
            account_number=lambda r: f"T{tag}{r['id']}",
        )
        in_account: Callable[[Any], int] = lambda r: account_ids[r["account_id"]]  # noqa: E731
        card_ids = copy(cards, cards.c.account_id.in_(account_ids), account_id=in_account)
        transaction_ids = copy(
            transactions,
            transactions.c.account_id.in_(account_ids),
            account_id=in_account,
            reference=lambda r: f"T{tag}{r['id']}",
        )
        copy(
            disputes,
            disputes.c.transaction_id.in_(transaction_ids),
            transaction_id=lambda r: transaction_ids[r["transaction_id"]],
        )
        ticket_ids = copy(
            tickets,
            tickets.c.customer_id == original.id,
            customer_id=customer_id,
            ticket_code=lambda r: f"T{tag}-{r['id']}",
            transaction_id=lambda r: transaction_ids.get(r["transaction_id"]),
        )
        copy(
            ticket_messages,
            ticket_messages.c.ticket_id.in_(ticket_ids),
            ticket_id=lambda r: ticket_ids[r["ticket_id"]],
        )
        open_ticket = conn.execute(
            select(tickets.c.id).where(
                tickets.c.customer_id == customer_id, tickets.c.status == "open"
            )
        ).scalar_one()
    return EvalCustomer(
        customer_id, open_ticket, list(transaction_ids.values()), list(card_ids.values())
    )


def _insert(conn: Connection, table: Any, **values: Any) -> int:
    row_id = conn.execute(insert(table).values(**values).returning(table.c.id)).scalar_one()
    return int(row_id)


def _rewrite_ticket(owner: Engine, ticket_id: int, text: TicketText) -> None:
    with owner.begin() as conn:
        conn.execute(
            update(tickets)
            .where(tickets.c.id == ticket_id)
            .values(subject=text.subject, opened_at=text.at)
        )
        conn.execute(
            update(ticket_messages)
            .where(ticket_messages.c.ticket_id == ticket_id)
            .values(body=text.body, sent_at=text.at)
        )


def _build(conn: Connection, setup: CustomerSetup, text: TicketText) -> EvalCustomer:
    tag = secrets.token_hex(6)
    customer_id = _insert(
        conn,
        customers,
        customer_code=f"CUST-T{tag}",
        full_name="Evaluation Customer",
        email=f"{tag}@example.test",
        phone="9000000000",
        kyc_status=setup.kyc,
        created_at=CUSTOMER_SINCE,
    )
    account_id = _insert(
        conn,
        accounts,
        customer_id=customer_id,
        account_number=f"T{tag}1234",
        account_type="savings",
        status="active",
        opening_balance_paise=OPENING_BALANCE_PAISE,
        opened_at=ACCOUNT_OPENED,
    )
    debits = [_debit(conn, account_id, f"T{tag}{i}", d) for i, d in enumerate(setup.debits)]
    made_cards = [
        _insert(
            conn,
            cards,
            account_id=account_id,
            last4=f"{4001 + i}",
            status=card.status,
            blocked_reason=card.blocked_reason,
            issued_at=ACCOUNT_OPENED,
        )
        for i, card in enumerate(setup.cards)
    ]

    def ticket(n: int, t: TicketText, status: str, about: int | None) -> int:
        ticket_id = _insert(
            conn,
            tickets,
            ticket_code=f"T{tag}-{n}",
            customer_id=customer_id,
            transaction_id=None if about is None else debits[about],
            subject=t.subject,
            status=status,
            opened_at=t.at,
        )
        _insert(
            conn,
            ticket_messages,
            ticket_id=ticket_id,
            sender="customer",
            body=t.body,
            sent_at=t.at,
        )
        return ticket_id

    for n, e in enumerate(setup.earlier_tickets, start=1):
        earlier = TicketText(subject=e.subject, body=e.body, at=e.at)
        ticket(n, earlier, "awaiting_customer", e.about)
    return EvalCustomer(customer_id, ticket(0, text, "open", None), debits, made_cards)


def _debit(conn: Connection, account_id: int, reference: str, debit: Debit) -> int:
    """A `reversed` debit gets its credit first: the status alone would be a false record."""
    values = {
        "account_id": account_id,
        "amount_paise": debit.amount_paise,
        "rail": debit.rail,
        "counterparty": debit.merchant or "someone@okrelay",
        "merchant": debit.merchant,
        "created_at": debit.at,
        "updated_at": debit.at,
    }
    returned = debit.status == "reversed"
    debit_id = _insert(
        conn,
        transactions,
        **values,
        direction="debit",
        reference=reference,
        status="failed" if returned else debit.status,
        posted_at=debit.at if debit.posted else None,
    )
    if returned:
        _insert(
            conn,
            transactions,
            **values,
            direction="credit",
            reference=f"{reference}-R",
            status="completed",
            posted_at=debit.at,
            reverses_transaction_id=debit_id,
        )
        conn.execute(
            update(transactions).where(transactions.c.id == debit_id).values(status="reversed")
        )
    return debit_id

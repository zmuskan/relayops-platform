"""Read queries behind the investigation tools. Every one is scoped to a customer in SQL."""

from datetime import date, datetime, time

from sqlalchemy import ColumnElement, Connection, Row, Select, select

from relayops.core.calendar import IST
from relayops.db.queries import account_balances
from relayops.db.tables import accounts, cards, customers, intents, tickets, transactions
from relayops.mcp_server.schemas import (
    AccountRef,
    AccountSummary,
    AccountSummaryResult,
    CardRef,
    CustomerProfile,
    CustomerProfileResult,
    HistoryEntry,
    TicketHistoryResult,
    TicketRef,
    TransactionHistoryResult,
    TransactionStatus,
    TransactionStatusResult,
    TransferDetails,
    TransferDetailsResult,
)

MAX_TICKETS = 50


def mask_account_number(number: str) -> str:
    """POL-COMMUNICATION: only the last four digits are ever shown."""
    return f"****{number[-4:]}"


def customer_profile(conn: Connection, customer_id: int) -> CustomerProfileResult:
    customer = conn.execute(select(customers).where(customers.c.id == customer_id)).one_or_none()
    if customer is None:
        return CustomerProfileResult(found=False)
    account_rows = conn.execute(
        select(accounts).where(accounts.c.customer_id == customer_id).order_by(accounts.c.id)
    )
    card_rows = conn.execute(
        select(cards)
        .join(accounts, cards.c.account_id == accounts.c.id)
        .where(accounts.c.customer_id == customer_id)
        .order_by(cards.c.id)
    )
    return CustomerProfileResult(
        found=True,
        profile=CustomerProfile(
            customer_code=customer.customer_code,
            full_name=customer.full_name,
            kyc_status=customer.kyc_status,
            accounts=[
                AccountRef(
                    account_id=a.id,
                    masked_account_number=mask_account_number(a.account_number),
                    status=a.status,
                )
                for a in account_rows
            ],
            cards=[
                CardRef(
                    card_id=c.id, last4=c.last4, status=c.status, blocked_reason=c.blocked_reason
                )
                for c in card_rows
            ],
        ),
    )


def _owned_account(
    conn: Connection, customer_id: int, account_id: int
) -> Row[tuple[object]] | None:
    return conn.execute(
        select(accounts).where(accounts.c.id == account_id, accounts.c.customer_id == customer_id)
    ).one_or_none()


def account_summary(conn: Connection, customer_id: int, account_id: int) -> AccountSummaryResult:
    account = _owned_account(conn, customer_id, account_id)
    if account is None:
        return AccountSummaryResult(found=False)
    return AccountSummaryResult(
        found=True,
        account=AccountSummary(
            account_id=account_id,
            masked_account_number=mask_account_number(account.account_number),
            account_type=account.account_type,
            status=account.status,
            balance_paise=account_balances(conn, account_id)[account_id],
        ),
    )


def transaction_history(
    conn: Connection, customer_id: int, account_id: int, since: date | None, limit: int
) -> TransactionHistoryResult:
    """Newest first. `since` is a date in the bank's own time zone (IST)."""
    if _owned_account(conn, customer_id, account_id) is None:
        return TransactionHistoryResult(found=False)
    query = select(transactions).where(transactions.c.account_id == account_id)
    if since is not None:
        query = query.where(transactions.c.created_at >= datetime.combine(since, time.min, IST))
    rows = conn.execute(
        query.order_by(transactions.c.created_at.desc(), transactions.c.id.desc()).limit(limit)
    )
    return TransactionHistoryResult(
        found=True,
        transactions=[
            HistoryEntry(
                transaction_id=t.id,
                direction=t.direction,
                amount_paise=t.amount_paise,
                rail=t.rail,
                status=t.status,
                merchant=t.merchant,
                posted_at=t.posted_at,
                created_at=t.created_at,
            )
            for t in rows
        ],
    )


def _owned_transaction(customer_id: int, match: ColumnElement[bool]) -> Select[tuple[object, ...]]:
    credit = transactions.alias("credit")
    return (
        select(transactions, credit.c.id.label("reversed_by"))
        .join(accounts, transactions.c.account_id == accounts.c.id)
        .outerjoin(credit, credit.c.reverses_transaction_id == transactions.c.id)
        .where(accounts.c.customer_id == customer_id, match)
    )


def transaction_status(
    conn: Connection, customer_id: int, transaction_id: int
) -> TransactionStatusResult:
    row = conn.execute(
        _owned_transaction(customer_id, transactions.c.id == transaction_id)
    ).one_or_none()
    if row is None:
        return TransactionStatusResult(found=False)
    return TransactionStatusResult(
        found=True,
        transaction=TransactionStatus(
            transaction_id=row.id,
            status=row.status,
            amount_paise=row.amount_paise,
            posted_at=row.posted_at,
            updated_at=row.updated_at,
            reversed_by_transaction_id=row.reversed_by,
        ),
    )


def transfer_details(
    conn: Connection, customer_id: int, match: ColumnElement[bool]
) -> TransferDetailsResult:
    """`match` selects by transaction id or by reference; ownership is always added."""
    row = conn.execute(_owned_transaction(customer_id, match)).one_or_none()
    if row is None:
        return TransferDetailsResult(found=False)
    return TransferDetailsResult(
        found=True,
        transfer=TransferDetails(
            transaction_id=row.id,
            rail=row.rail,
            reference=row.reference,
            counterparty=row.counterparty,
            direction=row.direction,
            amount_paise=row.amount_paise,
            status=row.status,
            posted_at=row.posted_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
            reversed_by_transaction_id=row.reversed_by,
        ),
    )


def ticket_history(conn: Connection, customer_id: int, ticket_id: int) -> TicketHistoryResult:
    """The customer's other tickets, newest first, without the one being investigated."""
    rows = conn.execute(
        select(tickets, intents.c.workflow)
        .outerjoin(intents, tickets.c.intent_id == intents.c.id)
        .where(tickets.c.customer_id == customer_id, tickets.c.id != ticket_id)
        .order_by(tickets.c.opened_at.desc(), tickets.c.id.desc())
        .limit(MAX_TICKETS)
    )
    return TicketHistoryResult(
        tickets=[
            TicketRef(
                ticket_code=t.ticket_code,
                status=t.status,
                subject=t.subject,
                opened_at=t.opened_at,
                workflow=t.workflow,
            )
            for t in rows
        ]
    )

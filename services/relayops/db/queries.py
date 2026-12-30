"""Read queries shared by tests and tools. SQLAlchemy Core only, bound parameters."""

from sqlalchemy import Connection, case, func, select

from relayops.db.tables import accounts, transactions


def account_balances(conn: Connection, account_id: int | None = None) -> dict[int, int]:
    """Balance per account in paise, in ONE set-based query; all accounts, or just one.

    Only posted transactions count: a pending or failed-unposted row has not moved money.
    LEFT JOIN keeps accounts with no postings at their opening balance.
    """
    signed = case(
        (transactions.c.posted_at.is_(None), 0),
        (transactions.c.direction == "credit", transactions.c.amount_paise),
        else_=-transactions.c.amount_paise,
    )
    statement = (
        select(
            accounts.c.id,
            accounts.c.opening_balance_paise + func.coalesce(func.sum(signed), 0),
        )
        .select_from(accounts.outerjoin(transactions, transactions.c.account_id == accounts.c.id))
        .group_by(accounts.c.id, accounts.c.opening_balance_paise)
    )
    if account_id is not None:
        statement = statement.where(accounts.c.id == account_id)
    return {row_id: int(balance) for row_id, balance in conn.execute(statement)}

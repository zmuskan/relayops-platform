"""account_balances issues exactly one statement (no query per account)."""

from sqlalchemy import Connection, create_engine, event
from sqlalchemy.pool import StaticPool

from relayops.db.queries import account_balances


def test_account_balances_runs_one_statement() -> None:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    with engine.connect() as conn:
        _create_schema(conn)
        statements.clear()
        balances = account_balances(conn)
    assert len(statements) == 1
    assert balances == {1: 900, 2: 500}


def _create_schema(conn: Connection) -> None:
    from sqlalchemy import text

    for stmt in (
        "CREATE TABLE accounts (id INTEGER PRIMARY KEY, opening_balance_paise INTEGER)",
        "CREATE TABLE transactions (id INTEGER PRIMARY KEY, account_id INTEGER, "
        "direction TEXT, amount_paise INTEGER, posted_at TEXT)",
        "INSERT INTO accounts VALUES (1, 1000), (2, 500)",
        "INSERT INTO transactions VALUES (1, 1, 'debit', 300, 'x'), (2, 1, 'credit', 200, 'x'),"
        " (3, 1, 'debit', 999, NULL)",
    ):
        conn.execute(text(stmt))

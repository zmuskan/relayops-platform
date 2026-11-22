"""Adversarial probes: can a writer break data invariants the database should enforce?

Every probe runs in a transaction that is rolled back.
"""

from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration


@pytest.fixture
def owner_conn(owner_engine: Engine) -> Iterator[Connection]:
    with owner_engine.connect() as conn:
        trans = conn.begin()
        yield conn
        trans.rollback()


def _insert_reversal(conn: Connection, original_id: int, amount_expr: str) -> None:
    conn.execute(
        text(
            "INSERT INTO transactions (account_id, direction, amount_paise, rail, status, "
            "reference, counterparty, reverses_transaction_id, posted_at, created_at, updated_at) "
            f"SELECT account_id, 'credit', {amount_expr}, rail, 'completed', 'ATTACK-REV', "
            "counterparty, id, now(), now(), now() FROM transactions WHERE id = :i"
        ),
        {"i": original_id},
    )


def test_attack_reversal_of_completed_transaction_is_rejected(owner_conn: Connection) -> None:
    original = owner_conn.execute(
        text("SELECT id FROM transactions WHERE status='completed' AND direction='debit' LIMIT 1")
    ).scalar_one()
    with pytest.raises(DBAPIError):
        _insert_reversal(owner_conn, original, "amount_paise")


def test_attack_reversal_with_different_amount_is_rejected(owner_conn: Connection) -> None:
    original = owner_conn.execute(
        text(
            "SELECT id FROM transactions WHERE status='reversed' AND direction='debit' "
            "AND id NOT IN (SELECT reverses_transaction_id FROM transactions "
            "WHERE reverses_transaction_id IS NOT NULL) LIMIT 1"
        )
    ).scalar()
    if original is None:  # every background reversed debit already has its credit
        original = owner_conn.execute(
            text("SELECT id FROM transactions WHERE status='failed' AND direction='debit' LIMIT 1")
        ).scalar_one()
    with pytest.raises(DBAPIError):
        _insert_reversal(owner_conn, original, "amount_paise * 100")


def test_attack_ticket_cannot_link_another_customers_transaction(
    role_engine: Callable[[str], Engine],
) -> None:
    with role_engine("relay_app").connect() as conn:
        trans = conn.begin()
        try:
            with pytest.raises(DBAPIError):
                conn.execute(
                    text(
                        "UPDATE tickets SET transaction_id = ("
                        "SELECT t.id FROM transactions t JOIN accounts a ON a.id=t.account_id "
                        "WHERE a.customer_id <> tickets.customer_id LIMIT 1) "
                        "WHERE id = (SELECT min(id) FROM tickets)"
                    )
                )
        finally:
            trans.rollback()

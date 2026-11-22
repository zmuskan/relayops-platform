"""Phase 2 schema: tables exist, metadata matches the database, CHECKs and keys hold.

Write tests run inside a transaction that is always rolled back, so they never change
the shared fixture data loaded for the session.
"""

from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import Connection, Engine, Table, text
from sqlalchemy.exc import DBAPIError

from relayops.db.tables import PHASE2_TABLES

pytestmark = pytest.mark.integration


@pytest.fixture
def owner_tx(owner_engine: Engine) -> Iterator[Connection]:
    """Owner connection inside a transaction that is rolled back after the test."""
    with owner_engine.connect() as conn:
        tx = conn.begin()
        try:
            yield conn
        finally:
            tx.rollback()


def sqlstate(error: DBAPIError) -> str | None:
    return getattr(error.orig, "sqlstate", None)


def test_all_phase2_tables_exist(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        present = set(
            conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                )
            ).scalars()
        )

    assert {table.name for table in PHASE2_TABLES} <= present


@pytest.mark.parametrize("table", PHASE2_TABLES, ids=lambda t: t.name)
def test_tables_metadata_matches_database(owner_engine: Engine, table: Table) -> None:
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name, is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :name"
            ),
            {"name": table.name},
        ).all()

    in_db = {name: nullable == "YES" for name, nullable in rows}
    in_metadata = {c.name: c.nullable for c in table.columns}
    assert in_metadata == in_db


def insert_customer_account(conn: Connection) -> int:
    customer_id = conn.execute(
        text(
            "INSERT INTO customers (customer_code, full_name, email, phone, kyc_status, "
            "created_at) VALUES ('CUST-TEST', 'Test Person', 't@example.test', '9000000000', "
            "'verified', now()) "
            "RETURNING id"
        )
    ).scalar_one()
    return int(
        conn.execute(
            text(
                "INSERT INTO accounts (customer_id, account_number, account_type, status, "
                "opening_balance_paise, opened_at) "
                "VALUES (:c, 'ACC-TEST', 'savings', 'active', 0, now()) RETURNING id"
            ),
            {"c": customer_id},
        ).scalar_one()
    )


def insert_transaction(conn: Connection, account_id: int, **overrides: object) -> int:
    values: dict[str, object] = {
        "account_id": account_id,
        "direction": "debit",
        "amount_paise": 100,
        "rail": "UPI",
        "status": "completed",
        "reference": "REF-TEST-1",
        "counterparty": "someone",
        "reverses": None,
        "posted": True,
    }
    values.update(overrides)
    return int(
        conn.execute(
            text(
                "INSERT INTO transactions (account_id, direction, amount_paise, rail, status, "
                "reference, counterparty, reverses_transaction_id, posted_at, created_at, "
                "updated_at) VALUES (:account_id, :direction, :amount_paise, :rail, :status, "
                ":reference, :counterparty, :reverses, "
                "CASE WHEN :posted THEN now() END, now(), now()) RETURNING id"
            ),
            values,
        ).scalar_one()
    )


def assert_rejected(conn: Connection, code: str, account_id: int, **overrides: object) -> None:
    with pytest.raises(DBAPIError) as exc:
        insert_transaction(conn, account_id, **overrides)
    assert sqlstate(exc.value) == code


def test_transaction_amount_must_be_positive(owner_tx: Connection) -> None:
    assert_rejected(owner_tx, "23514", insert_customer_account(owner_tx), amount_paise=0)


def test_initiated_transaction_cannot_be_posted(owner_tx: Connection) -> None:
    assert_rejected(owner_tx, "23514", insert_customer_account(owner_tx), status="initiated")


def test_completed_transaction_must_be_posted(owner_tx: Connection) -> None:
    assert_rejected(owner_tx, "23514", insert_customer_account(owner_tx), posted=False)


def test_reversal_must_be_credit(owner_tx: Connection) -> None:
    account_id = insert_customer_account(owner_tx)
    original = insert_transaction(owner_tx, account_id, status="failed")

    assert_rejected(owner_tx, "23514", account_id, reference="REF-TEST-2", reverses=original)


def test_second_reversal_of_same_transaction_rejected(owner_tx: Connection) -> None:
    account_id = insert_customer_account(owner_tx)
    original = insert_transaction(owner_tx, account_id, status="failed")
    insert_transaction(
        owner_tx, account_id, direction="credit", reference="REF-TEST-2", reverses=original
    )

    assert_rejected(
        owner_tx,
        "23505",
        account_id,
        direction="credit",
        reference="REF-TEST-3",
        reverses=original,
    )


def test_embedding_dimension_is_384(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        type_name = conn.execute(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'knowledge_chunks'::regclass AND attname = 'embedding'"
            )
        ).scalar_one()

    assert type_name == "vector(384)"


def test_migration_round_trip(owner_engine: Engine, run_alembic_cmd: Callable[..., None]) -> None:
    """Downgrade to 0002 and back must leave the same columns."""

    def snapshot() -> list[tuple[str, str, str]]:
        with owner_engine.connect() as conn:
            return [
                tuple(row)
                for row in conn.execute(
                    text(
                        "SELECT table_name, column_name, data_type FROM information_schema.columns "
                        "WHERE table_schema = 'public' ORDER BY 1, 2"
                    )
                )
            ]

    before = snapshot()
    run_alembic_cmd("downgrade", "0002")
    run_alembic_cmd("upgrade", "head")

    assert snapshot() == before

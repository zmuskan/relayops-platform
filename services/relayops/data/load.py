"""Load a Dataset into the database with COPY, and checksum what the database holds.

COPY is used because it is far faster than row-by-row INSERT over Neon's network link.
It accepts explicit ids for GENERATED ALWAYS identity columns, so fixture ids stay
stable; afterwards each identity sequence is moved past the loaded ids.
"""

import hashlib
import json
from collections.abc import Iterator, Sequence
from dataclasses import astuple
from datetime import UTC, datetime

import psycopg
from psycopg import sql
from sqlalchemy import Engine, Table, select

from relayops.data.fixtures import Dataset
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.db import tables

# Tables a Dataset carries; intents come from INTENT_WORKFLOWS, knowledge stays empty.
_DATASET_TABLES = (
    tables.customers,
    tables.accounts,
    tables.cards,
    tables.transactions,
    tables.tickets,
    tables.ticket_messages,
    tables.disputes,
    tables.staff,
)


def _intent_rows() -> list[tuple[int, str, str]]:
    """Intents get ids 1..N in label order, so they are the same on every load."""
    return [
        (i, label, INTENT_WORKFLOWS[label])
        for i, label in enumerate(sorted(INTENT_WORKFLOWS), start=1)
    ]


def _rows_for(table: Table, ds: Dataset) -> Sequence[tuple[object, ...]]:
    """Rows in id order; dataclass field order equals table column order."""
    if table is tables.intents:
        return _intent_rows()
    records = sorted(getattr(ds, table.name), key=lambda record: record.id)
    return [astuple(record) for record in records]


def _copy_table(
    cur: psycopg.Cursor[tuple[object, ...]], table: Table, rows: Sequence[object]
) -> None:
    columns = sql.SQL(", ").join(sql.Identifier(c.name) for c in table.columns)
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier(table.name), columns)
    with cur.copy(statement) as copy:
        for row in rows:
            copy.write_row(row)  # type: ignore[arg-type]


def _advance_identity(cur: psycopg.Cursor[tuple[object, ...]], table: Table) -> None:
    """Next generated id = max(id) + 1 (or 1 for an empty table)."""
    cur.execute(
        sql.SQL(
            "SELECT setval(pg_get_serial_sequence({name}, 'id'), "
            "COALESCE(max(id), 1), max(id) IS NOT NULL) FROM {table}"
        ).format(name=sql.Literal(table.name), table=sql.Identifier(table.name))
    )


def load_dataset(engine: Engine, ds: Dataset) -> dict[str, int]:
    """Insert the dataset and intents in one transaction; return rows loaded per table."""
    counts: dict[str, int] = {}
    raw = engine.raw_connection()
    try:
        conn: psycopg.Connection[tuple[object, ...]] = raw.driver_connection  # type: ignore[assignment]
        with conn.cursor() as cur:
            for table in tables.PHASE2_TABLES:
                if table is tables.intents or table in _DATASET_TABLES:
                    rows = _rows_for(table, ds)
                    _copy_table(cur, table, rows)
                    counts[table.name] = len(rows)
                else:
                    counts[table.name] = 0
                _advance_identity(cur, table)
        conn.commit()
    finally:
        raw.close()
    return counts


def _canonical(value: object) -> object:
    """Datetimes as UTC ISO, floats via repr, so the hash ignores session settings."""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, float):
        return repr(value)
    return value


def _stored_rows(engine: Engine, table: Table) -> Iterator[tuple[object, ...]]:
    with engine.connect() as conn:
        for row in conn.execute(select(table).order_by(table.c.id)):
            yield tuple(row)


def db_checksum(engine: Engine) -> str:
    """SHA-256 over every loaded row of every Phase 2 table, in table and id order."""
    digest = hashlib.sha256()
    for table in tables.PHASE2_TABLES:
        if table.name.startswith("knowledge_"):
            continue  # Phase 3 owns these; the vector column has no stable text form here.
        for row in _stored_rows(engine, table):
            values = [_canonical(v) for v in row]
            digest.update(json.dumps(values, separators=(",", ":")).encode())
            digest.update(b"\n")
        digest.update(f"--{table.name}--".encode())
    return digest.hexdigest()

"""Loader and checksum against the real test database."""

import time

import pytest
from sqlalchemy import Engine, text

from relayops.data.fixtures import build_population
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.data.load import db_checksum, load_dataset
from relayops.data.rebuild import rebuild_test_database
from relayops.data.scenarios import add_scenarios
from relayops.db import tables

pytestmark = pytest.mark.integration

GOLDEN_DB_CHECKSUM = "e0caba0795ec5309c929410fe6662ae8d3fb17a225a05dd4913e60262e647dda"
LOAD_BUDGET_SECONDS = 30.0


def test_loaded_counts_match_dataset(owner_engine: Engine) -> None:
    ds = add_scenarios(build_population())
    expected = {
        "customers": len(ds.customers),
        "accounts": len(ds.accounts),
        "cards": len(ds.cards),
        "transactions": len(ds.transactions),
        "intents": len(INTENT_WORKFLOWS),
        "tickets": len(ds.tickets),
        "ticket_messages": len(ds.ticket_messages),
        "disputes": len(ds.disputes),
        "staff": len(ds.staff),
        "knowledge_documents": 0,
        "knowledge_chunks": 0,
    }
    with owner_engine.connect() as conn:
        actual = {
            table.name: conn.execute(text(f"SELECT count(*) FROM {table.name}")).scalar_one()
            for table in tables.PHASE2_TABLES
        }

    assert actual == expected


def test_db_checksum_matches_golden(owner_engine: Engine) -> None:
    assert db_checksum(owner_engine) == GOLDEN_DB_CHECKSUM


def test_rebuild_reproduces_session_checksum(owner_engine: Engine) -> None:
    before = db_checksum(owner_engine)
    rebuild_test_database()

    assert db_checksum(owner_engine) == before


def test_identity_continues_after_load(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        top = conn.execute(text("SELECT max(id) FROM staff")).scalar_one()
        new_id = conn.execute(
            text(
                "INSERT INTO staff (staff_code, full_name, role) "
                "VALUES ('STAFF-NEW', 'New Person', 'agent') RETURNING id"
            )
        ).scalar_one()
        conn.rollback()

    assert new_id == top + 1


def test_load_within_budget(owner_engine: Engine) -> None:
    ds = add_scenarios(build_population())
    with owner_engine.connect() as conn:
        conn.execute(text("TRUNCATE " + ", ".join(t.name for t in reversed(tables.PHASE2_TABLES))))
        conn.commit()

    started = time.monotonic()
    load_dataset(owner_engine, ds)
    elapsed = time.monotonic() - started

    assert elapsed < LOAD_BUDGET_SECONDS

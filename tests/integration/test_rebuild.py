"""Loader and checksum against the real test database."""

import pytest
from sqlalchemy import Engine, text

from relayops.data.fixtures import build_population
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.data.load import db_checksum
from relayops.data.scenarios import add_scenarios
from relayops.db import tables
from tests.integration.conftest import SessionDatabase

pytestmark = pytest.mark.integration

GOLDEN_DB_CHECKSUM = "c65a2796db96bd2d16c065eac76070cd8387ef1b83f03589b162363866969b74"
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
    }
    # Knowledge tables are filled by ingestion (Phase 4 tests run earlier in the same
    # session), not by the fixture load, so they are outside this comparison.
    with owner_engine.connect() as conn:
        actual = {
            table.name: conn.execute(text(f"SELECT count(*) FROM {table.name}")).scalar_one()
            for table in tables.PHASE2_TABLES
            if table.name in expected
        }

    assert actual == expected


def test_db_checksum_matches_golden(owner_engine: Engine) -> None:
    assert db_checksum(owner_engine) == GOLDEN_DB_CHECKSUM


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


def test_load_within_budget(session_db: SessionDatabase) -> None:
    """The session setup timed the full load on Neon."""
    assert session_db.load_seconds < LOAD_BUDGET_SECONDS

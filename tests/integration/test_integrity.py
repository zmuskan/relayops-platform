"""Data-integrity checks on the loaded test database (population plus scenarios)."""

import pytest
from sqlalchemy import Engine, Table, and_, func, select

from relayops.data.fixtures import Dataset, build_population
from relayops.data.scenarios import SCENARIOS, add_scenarios
from relayops.db import tables
from relayops.db.queries import account_balances

pytestmark = pytest.mark.integration

SCENARIO_CODE_PREFIX = "CUST-9"


@pytest.fixture(scope="module")
def dataset() -> Dataset:
    return add_scenarios(build_population())


def _count(engine: Engine, table: Table) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table)).scalar_one()


def test_no_orphans(owner_engine: Engine) -> None:
    checked = 0
    with owner_engine.connect() as conn:
        for table in tables.PHASE2_TABLES:
            for fk in table.foreign_keys:
                parent = fk.column.table.alias("parent")
                child_col = fk.parent
                orphans = conn.execute(
                    select(func.count())
                    .select_from(table.outerjoin(parent, child_col == parent.c[fk.column.name]))
                    .where(and_(child_col.is_not(None), parent.c[fk.column.name].is_(None)))
                ).scalar_one()
                assert orphans == 0, f"{table.name}.{child_col.name} has orphans"
                checked += 1
    assert checked > 0
    assert _count(owner_engine, tables.transactions) > 0


def test_balances_match_python_recomputation(owner_engine: Engine, dataset: Dataset) -> None:
    expected = {a.id: a.opening_balance_paise for a in dataset.accounts}
    for t in dataset.transactions:
        if t.posted_at is not None:
            expected[t.account_id] += t.amount_paise if t.direction == "credit" else -t.amount_paise
    with owner_engine.connect() as conn:
        actual = account_balances(conn)
    assert len(expected) > 0
    assert actual == expected


def test_no_negative_balances(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        balances = account_balances(conn)
    assert len(balances) > 0
    assert [i for i, b in balances.items() if b < 0] == []


def test_every_reversed_has_exactly_one_reversal_credit(owner_engine: Engine) -> None:
    t = tables.transactions
    r = t.alias("r")
    with owner_engine.connect() as conn:
        reversed_count = conn.execute(
            select(func.count()).select_from(t).where(t.c.status == "reversed")
        ).scalar_one()
        rows = conn.execute(
            select(t.c.id, func.count(r.c.id))
            .select_from(t.outerjoin(r, r.c.reverses_transaction_id == t.c.id))
            .where(t.c.status == "reversed")
            .group_by(t.c.id)
        ).all()
        stray = conn.execute(
            select(func.count())
            .select_from(r.join(t, r.c.reverses_transaction_id == t.c.id))
            .where(t.c.status != "reversed")
        ).scalar_one()
    assert reversed_count > 0
    assert len(rows) == reversed_count
    assert all(n == 1 for _, n in rows)
    assert stray == 0


def test_failed_with_debit_only_in_scenarios(owner_engine: Engine) -> None:
    t, a, c = tables.transactions, tables.accounts, tables.customers
    with owner_engine.connect() as conn:
        codes = set(
            conn.execute(
                select(c.c.customer_code)
                .select_from(t.join(a, t.c.account_id == a.c.id).join(c, a.c.customer_id == c.c.id))
                .where(
                    t.c.direction == "debit",
                    t.c.status == "failed",
                    t.c.posted_at.is_not(None),
                )
            ).scalars()
        )
    assert codes, "scenarios must include a failed-with-debit case"
    assert SCENARIOS["example_failed_with_debit"] in codes
    assert all(code.startswith(SCENARIO_CODE_PREFIX) for code in codes)


def test_ticket_transaction_belongs_to_ticket_customer(owner_engine: Engine) -> None:
    tk, t, a = tables.tickets, tables.transactions, tables.accounts
    with owner_engine.connect() as conn:
        linked = conn.execute(
            select(func.count()).select_from(tk).where(tk.c.transaction_id.is_not(None))
        ).scalar_one()
        mismatched = conn.execute(
            select(func.count())
            .select_from(
                tk.join(t, tk.c.transaction_id == t.c.id).join(a, t.c.account_id == a.c.id)
            )
            .where(a.c.customer_id != tk.c.customer_id)
        ).scalar_one()
    assert linked > 0
    assert mismatched == 0


def test_status_posted_rules_hold(owner_engine: Engine) -> None:
    t, a, c = tables.transactions, tables.accounts, tables.customers
    with owner_engine.connect() as conn:
        total = conn.execute(select(func.count()).select_from(t)).scalar_one()
        settled_unposted = conn.execute(
            select(func.count())
            .select_from(t)
            .where(t.c.status.in_(("completed", "reversed")), t.c.posted_at.is_(None))
        ).scalar_one()
        open_posted = conn.execute(
            select(func.count())
            .select_from(t)
            .where(t.c.status == "initiated", t.c.posted_at.is_not(None))
        ).scalar_one()
        unsettled_posted_non_scenario = conn.execute(
            select(func.count())
            .select_from(t.join(a, t.c.account_id == a.c.id).join(c, a.c.customer_id == c.c.id))
            .where(
                t.c.status.in_(("failed", "pending")),
                t.c.posted_at.is_not(None),
                c.c.customer_code.not_like(f"{SCENARIO_CODE_PREFIX}%"),
            )
        ).scalar_one()
    assert total > 0
    assert settled_unposted == 0
    assert open_posted == 0
    assert unsettled_posted_non_scenario == 0

"""Run Alembic migrations in-process, plus the advisory lock for the shared test database.

In-process saves a Python start-up per call (~6 s each on this machine) compared with
`python -m alembic`. The target (`dev` / `test`) is passed exactly like `-x target=...`,
so database/migrations/env.py still refuses to run without one.

Safety-critical: lead engineer only (AGENTS.md §5).
"""

from argparse import Namespace
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text

REPO_ROOT = Path(__file__).resolve().parents[3]
# One fixed key: every process that rebuilds the test database takes this lock first, so
# two test runs (or a test run and `rebuild-db --target test`) can't interleave DDL.
TEST_DB_LOCK_KEY = 72_026_112_0


def alembic_config(target: str) -> Config:
    return Config(str(REPO_ROOT / "alembic.ini"), cmd_opts=Namespace(x=[f"target={target}"]))


def upgrade(target: str, revision: str = "head") -> None:
    command.upgrade(alembic_config(target), revision)


def downgrade(target: str, revision: str) -> None:
    command.downgrade(alembic_config(target), revision)


def discard_escalations(engine: Engine) -> None:
    """Only before a rebuild, which drops the table anyway.

    Going back past 0008 refuses while an escalation uses one of its newer reasons, so that
    nobody loses history by accident. A rebuild is asked to lose it.
    """
    with engine.begin() as conn:
        if conn.execute(text("SELECT to_regclass('public.escalations')")).scalar_one() is not None:
            conn.execute(text("TRUNCATE escalations"))


@contextmanager
def test_database_lock(engine: Engine) -> Iterator[None]:
    """Hold a session-level advisory lock for the duration of the block (waits if taken)."""
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": TEST_DB_LOCK_KEY})
        conn.commit()
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": TEST_DB_LOCK_KEY})
            conn.commit()

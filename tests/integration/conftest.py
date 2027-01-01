"""Fixtures for tests against the Neon TEST database only (never dev).

Once per session, holding an advisory lock so concurrent runs can't interleave:
ensure roles → downgrade base → upgrade head → round trip to 0002 and back (schema
must be unchanged) → load the fixture dataset (timed). Tests that write roll back, so
every integration test sees the same loaded data regardless of file order.
"""

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import Engine, text

from relayops.agent.checkpoints import ThreadedPostgresSaver, checkpoint_pool
from relayops.core.config import Settings, load_settings, role_url
from relayops.data.fixtures import build_population
from relayops.data.load import load_dataset
from relayops.data.scenarios import add_scenarios
from relayops.db import migrate
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import ensure_roles, passwords_from
from relayops.db.safety import unsafe_test_database_reason
from relayops.ingestion.documents import load_documents
from relayops.ingestion.embedder import FakeEmbedder
from relayops.ingestion.ingest import CORPUS_DIR, ingest
from tests.integration.agent_world import World
from tests.integration.bank import Bank


@pytest.fixture(scope="session")
def settings() -> Settings:
    return load_settings()


@pytest.fixture(scope="session")
def test_owner_url(settings: Settings) -> str:
    assert settings.test_owner_database_url is not None
    return psycopg_url(settings.test_owner_database_url.get_secret_value())


@dataclass(frozen=True)
class SessionDatabase:
    """What the session setup observed, for tests to assert on."""

    schema_before_round_trip: list[tuple[str, str, str]]
    schema_after_round_trip: list[tuple[str, str, str]]
    load_seconds: float


def schema_snapshot(engine: Engine) -> list[tuple[str, str, str]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT table_name, column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'public' ORDER BY 1, 2"
            )
        )
        return [(str(a), str(b), str(c)) for a, b, c in rows]


@pytest.fixture(scope="session", autouse=True)
def session_db(settings: Settings, test_owner_url: str) -> Iterator[SessionDatabase]:
    unsafe = unsafe_test_database_reason(
        settings.owner_database_url.get_secret_value(), test_owner_url
    )
    if unsafe is not None:
        pytest.exit(f"Refusing to rebuild the test database: {unsafe}", returncode=2)
    engine = create_engine_for(test_owner_url)
    try:
        with migrate.test_database_lock(engine):
            ensure_roles(test_owner_url, passwords_from(settings))
            migrate.discard_escalations(engine)
            migrate.downgrade("test", "base")
            migrate.upgrade("test")
            before = schema_snapshot(engine)
            migrate.downgrade("test", "0002")
            migrate.upgrade("test")
            after = schema_snapshot(engine)
            started = time.monotonic()
            load_dataset(engine, add_scenarios(build_population()))
            observed = SessionDatabase(before, after, time.monotonic() - started)
            yield observed
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def owner_engine(test_owner_url: str) -> Iterator[Engine]:
    engine = create_engine_for(test_owner_url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def role_engine(settings: Settings, test_owner_url: str) -> Iterator[Callable[[str], Engine]]:
    """Factory: an engine logged in as the given runtime role on the test database."""
    passwords = passwords_from(settings)
    engines: dict[str, Engine] = {}

    def make(role: str) -> Engine:
        if role not in engines:
            engines[role] = create_engine_for(role_url(test_owner_url, role, passwords[role]))
        return engines[role]

    yield make
    for engine in engines.values():
        engine.dispose()


@pytest.fixture
def bank(owner_engine: Engine) -> Iterator[Bank]:
    """Creates committed customers for tests that need several roles at once; removes them after."""
    made = Bank(owner_engine)
    try:
        yield made
    finally:
        made.remove_everything()


@pytest.fixture(scope="session")
def saver(settings: Settings, test_owner_url: str) -> Iterator[ThreadedPostgresSaver]:
    url = role_url(test_owner_url, "relay_app", passwords_from(settings)["relay_app"])
    pool, checkpointer = checkpoint_pool(url)
    with pool:
        yield checkpointer


@pytest.fixture
def world(
    role_engine: Callable[[str], Engine],
    owner_engine: Engine,
    bank: Bank,
    saver: ThreadedPostgresSaver,
) -> World:
    ingest(owner_engine, load_documents(CORPUS_DIR), FakeEmbedder())
    return World(role_engine, bank, saver)

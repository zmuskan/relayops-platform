"""Fixtures for tests against the Neon TEST database only (never dev).

Once per session: ensure roles, then rebuild the schema with Alembic (downgrade base,
upgrade head), so every run starts from the migrations, not from leftover state.
"""

import subprocess
import sys
from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import Engine

from relayops.core.config import Settings, load_settings, role_url
from relayops.data.fixtures import build_population
from relayops.data.load import load_dataset
from relayops.data.scenarios import add_scenarios
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import ensure_roles, passwords_from
from relayops.db.safety import unsafe_test_database_reason


@pytest.fixture(scope="session")
def settings() -> Settings:
    return load_settings()


@pytest.fixture(scope="session")
def test_owner_url(settings: Settings) -> str:
    assert settings.test_owner_database_url is not None
    return psycopg_url(settings.test_owner_database_url.get_secret_value())


def run_alembic(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "alembic", "-x", "target=test", *args], check=True)


@pytest.fixture(scope="session")
def run_alembic_cmd() -> Callable[..., None]:
    """Run an Alembic command against the TEST database."""
    return run_alembic


@pytest.fixture(scope="session", autouse=True)
def migrated_test_db(settings: Settings, test_owner_url: str) -> None:
    unsafe = unsafe_test_database_reason(
        settings.owner_database_url.get_secret_value(), test_owner_url
    )
    if unsafe is not None:
        pytest.exit(f"Refusing to rebuild the test database: {unsafe}", returncode=2)
    ensure_roles(test_owner_url, passwords_from(settings))
    run_alembic("downgrade", "base")
    run_alembic("upgrade", "head")
    engine = create_engine_for(test_owner_url)
    try:
        load_dataset(engine, add_scenarios(build_population()))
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

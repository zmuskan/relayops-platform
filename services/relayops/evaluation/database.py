"""The test database, rebuilt and held for as long as a caller needs it.

Same checks and lock as the integration tests, so two users can never disturb each other.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine

from relayops.core.config import Settings
from relayops.data.fixtures import build_population
from relayops.data.load import load_dataset
from relayops.data.scenarios import add_scenarios
from relayops.db import migrate
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import ensure_roles, passwords_from
from relayops.db.safety import unsafe_test_database_reason
from relayops.ingestion.documents import load_documents
from relayops.ingestion.embedder import Embedder
from relayops.ingestion.ingest import CORPUS_DIR, ingest


class UnsafeDatabase(Exception):
    """The configured test database might not be a test database."""


@contextmanager
def fresh_test_database(settings: Settings, embedder: Embedder) -> Iterator[Engine]:
    """The demo data and the policies, in a database that is emptied first."""
    if settings.test_owner_database_url is None:
        raise UnsafeDatabase("RELAYOPS_TEST_OWNER_DATABASE_URL is not set")
    url = psycopg_url(settings.test_owner_database_url.get_secret_value())
    unsafe = unsafe_test_database_reason(settings.owner_database_url.get_secret_value(), url)
    if unsafe is not None:
        raise UnsafeDatabase(unsafe)
    owner = create_engine_for(url)
    try:
        with migrate.test_database_lock(owner):
            ensure_roles(url, passwords_from(settings))
            migrate.discard_escalations(owner)
            migrate.downgrade("test", "base")
            migrate.upgrade("test")
            load_dataset(owner, add_scenarios(build_population()))
            ingest(owner, load_documents(CORPUS_DIR), embedder)
            yield owner
    finally:
        owner.dispose()

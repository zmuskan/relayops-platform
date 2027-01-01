"""The checkpoint tables match the library that uses them, and load only our own types."""

from collections.abc import Callable, Iterator

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from sqlalchemy import Engine, text

from relayops.agent.checkpoints import serializer
from relayops.agent.state import STATE_TYPES, ExtractedFields
from relayops.db.engine import libpq_url

pytestmark = pytest.mark.integration

TABLES = ("checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes")
SCRATCH = "library_setup"


@pytest.fixture
def library_schema(owner_engine: Engine, test_owner_url: str) -> Iterator[str]:
    """What the installed library creates by itself, in a schema of its own."""
    with owner_engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {SCRATCH} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA {SCRATCH}"))
    try:
        with psycopg.connect(
            libpq_url(test_owner_url),
            autocommit=True,
            row_factory=dict_row,
            options=f"-c search_path={SCRATCH}",
        ) as conn:
            PostgresSaver(conn).setup()
        yield SCRATCH
    finally:
        with owner_engine.begin() as owner:
            owner.execute(text(f"DROP SCHEMA {SCRATCH} CASCADE"))


def describe(engine: Engine, schema: str) -> dict[str, list[tuple[object, ...]]]:
    with engine.connect() as conn:
        parameters = {"schema": schema, "tables": list(TABLES)}
        columns = conn.execute(
            text(
                "SELECT table_name, column_name, data_type, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = :schema AND table_name = ANY(:tables) ORDER BY 1, 2"
            ),
            parameters,
        )
        indexes = conn.execute(
            text(
                "SELECT tablename, indexname, replace(indexdef, schemaname || '.', '') "
                "FROM pg_indexes WHERE schemaname = :schema AND tablename = ANY(:tables) "
                "ORDER BY 1, 2"
            ),
            parameters,
        )
        versions = conn.execute(text(f"SELECT v FROM {schema}.checkpoint_migrations ORDER BY v"))
        return {
            "columns": [tuple(r) for r in columns],
            "indexes": [tuple(r) for r in indexes],
            "versions": [tuple(r) for r in versions],
        }


def test_tables_are_what_the_library_would_create(
    owner_engine: Engine, library_schema: str
) -> None:
    ours, theirs = describe(owner_engine, "public"), describe(owner_engine, library_schema)

    assert ours == theirs
    assert len(ours["versions"]) == len(PostgresSaver.MIGRATIONS)


def test_relay_app_cannot_delete_or_change_saved_values(
    role_engine: Callable[[str], Engine],
) -> None:
    for statement in (
        "DELETE FROM checkpoints",
        "DELETE FROM checkpoint_writes",
        "UPDATE checkpoint_blobs SET blob = NULL",
    ):
        with (
            pytest.raises(Exception, match="permission denied"),
            role_engine("relay_app").begin() as conn,
        ):
            conn.execute(text(statement))


def test_only_state_types_are_rebuilt() -> None:
    from relayops.core.llm import Usage

    serde = serializer()

    assert serde.loads_typed(serde.dumps_typed(ExtractedFields(amount_paise=5))) == (
        ExtractedFields(amount_paise=5)
    )
    assert not isinstance(serde.loads_typed(serde.dumps_typed(Usage(1, 2))), Usage)
    assert Usage not in STATE_TYPES

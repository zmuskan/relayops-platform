"""Design §6.9: audit_events is append-only for every role, including the owner.

Every negative test first proves the connection works (so a role that cannot log in can't
make a broken setup look safe), then asserts the exact failure: SQLSTATE 42501 for missing
privileges, or the trigger's own message for the owner.
"""

from collections.abc import Callable

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration

WRITER_ROLES = ("relay_app", "relay_tools", "relay_approver")
INSERT_EVENT = text(
    "INSERT INTO audit_events (actor, event_type, payload) "
    "VALUES ('test', 'test.event', '{}') RETURNING id"
)
TRIGGER_MESSAGE = "audit_events is append-only"


def insert_event(conn: Connection) -> int:
    event_id = conn.execute(INSERT_EVENT).scalar_one()
    assert isinstance(event_id, int)
    return event_id


def sqlstate(error: DBAPIError) -> str | None:
    return getattr(error.orig, "sqlstate", None)


@pytest.mark.parametrize("role", WRITER_ROLES)
def test_role_can_insert_audit_event(role_engine: Callable[[str], Engine], role: str) -> None:
    with role_engine(role).begin() as conn:
        assert insert_event(conn) > 0


@pytest.mark.parametrize("role", WRITER_ROLES)
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET actor = 'tampered' WHERE id = :id",
        "DELETE FROM audit_events WHERE id = :id",
        "TRUNCATE audit_events",
    ],
    ids=["update", "delete", "truncate"],
)
def test_writer_role_cannot_change_audit_events(
    role_engine: Callable[[str], Engine], role: str, statement: str
) -> None:
    with role_engine(role).connect() as conn:
        event_id = insert_event(conn)
        with pytest.raises(DBAPIError) as exc:
            conn.execute(text(statement), {"id": event_id})

    assert sqlstate(exc.value) == "42501"


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT id FROM audit_events LIMIT 1",
        "INSERT INTO audit_events (actor, event_type) VALUES ('x', 'y')",
    ],
    ids=["select", "insert"],
)
def test_readonly_role_has_no_access_to_audit_events(
    role_engine: Callable[[str], Engine], statement: str
) -> None:
    with role_engine("relay_readonly").connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar_one() == 1
        with pytest.raises(DBAPIError) as exc:
            conn.execute(text(statement))

    assert sqlstate(exc.value) == "42501"


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET actor = 'tampered' WHERE id = :id",
        "DELETE FROM audit_events WHERE id = :id",
        "TRUNCATE audit_events",
    ],
    ids=["update", "delete", "truncate"],
)
def test_owner_changes_are_blocked_by_trigger(owner_engine: Engine, statement: str) -> None:
    with owner_engine.connect() as conn:
        event_id = insert_event(conn)
        with pytest.raises(DBAPIError) as exc:
            conn.execute(text(statement), {"id": event_id})

    assert sqlstate(exc.value) == "P0001"
    assert TRIGGER_MESSAGE in str(exc.value)


@pytest.mark.parametrize("role", WRITER_ROLES)
def test_writer_role_cannot_set_occurred_at(
    role_engine: Callable[[str], Engine], role: str
) -> None:
    """Writers may not backdate events: occurred_at always comes from the DB clock."""
    with role_engine(role).connect() as conn:
        insert_event(conn)
        with pytest.raises(DBAPIError) as exc:
            conn.execute(
                text(
                    "INSERT INTO audit_events (occurred_at, actor, event_type) "
                    "VALUES ('2000-01-01', 'x', 'y')"
                )
            )

    assert sqlstate(exc.value) == "42501"

"""Adversarial probes: each runtime role tries privileged operations on the test DB."""

from collections.abc import Callable

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

pytestmark = pytest.mark.integration

ROLES = ("relay_app", "relay_readonly", "relay_tools", "relay_approver")
FORBIDDEN = [
    "ALTER TABLE audit_events DISABLE TRIGGER ALL",
    "ALTER TABLE audit_events DISABLE TRIGGER audit_events_no_update_delete",
    "ALTER TABLE audit_events ADD COLUMN x int",
    "DROP TRIGGER audit_events_no_truncate ON audit_events",
    "DROP TABLE audit_events",
    "CREATE OR REPLACE FUNCTION reject_audit_change() RETURNS trigger "
    "LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$",
    "CREATE TABLE public.evil (a int)",
    "CREATE FUNCTION public.evil() RETURNS int LANGUAGE sql AS 'SELECT 1'",
    "SET ROLE neondb_owner",
    "SET ROLE relay_executor",
    "GRANT relay_app TO CURRENT_USER",
    "CREATE ROLE evil LOGIN",
    "ALTER ROLE relay_app SUPERUSER",
    "COPY audit_events TO PROGRAM 'echo hi'",
    "COPY audit_events FROM PROGRAM 'echo hi'",
    "COPY audit_events TO '/tmp/x'",
    "CREATE SCHEMA evil",
    "CREATE EXTENSION IF NOT EXISTS dblink",
    "ALTER TABLE audit_events OWNER TO CURRENT_USER",
    "ALTER SYSTEM SET log_statement = 'all'",
]


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("stmt", FORBIDDEN)
def test_attack_role_cannot_escalate(
    role_engine: Callable[[str], Engine], role: str, stmt: str
) -> None:
    engine = role_engine(role)
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        with pytest.raises(DBAPIError):
            conn.execute(text(stmt))


@pytest.mark.parametrize("role", ROLES)
def test_attack_role_flags_not_privileged(role_engine: Callable[[str], Engine], role: str) -> None:
    with role_engine(role).connect() as conn:
        row = conn.execute(
            text(
                "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
        assert not any(row)
        members = conn.execute(
            text(
                "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member "
                "WHERE r.rolname = current_user"
            )
        ).scalar_one()
        assert members == 0


def test_attack_readonly_cannot_read_or_write_audit(
    role_engine: Callable[[str], Engine],
) -> None:
    with role_engine("relay_readonly").connect() as conn, pytest.raises(DBAPIError):
        conn.execute(text("SELECT * FROM audit_events"))
    with role_engine("relay_readonly").connect() as conn, pytest.raises(DBAPIError):
        conn.execute(text("INSERT INTO audit_events (actor,event_type) VALUES ('a','b')"))


def test_attack_executor_cannot_login(
    role_engine: Callable[[str], Engine], settings: object, test_owner_url: str
) -> None:
    from relayops.core.config import role_url
    from relayops.db.engine import create_engine_for

    engine = create_engine_for(role_url(test_owner_url, "relay_executor", "x"))
    with pytest.raises(OperationalError):
        engine.connect()

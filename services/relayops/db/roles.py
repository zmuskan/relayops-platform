"""Create the scoped database roles (design §6.8) and keep their passwords in sync with .env.

Roles live outside Alembic on purpose: they belong to the Neon branch (shared by the dev
and test databases), carry secrets, and must have passwords re-applied whenever .env
changes. Identifiers and passwords go through psycopg.sql, never string formatting, and
never through argv or `alembic --sql` output.

Safety-critical: lead engineer only (AGENTS.md §5).
"""

import argparse
from collections.abc import Iterable

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

from relayops.core.config import ConfigError, Settings, load_settings

RUNTIME_LOGIN_ROLES = ("relay_app", "relay_readonly", "relay_tools", "relay_approver")
EXECUTOR_ROLE = "relay_executor"


def psycopg_url(url: str) -> str:
    """SQLAlchemy URL using the psycopg 3 driver."""
    return make_url(url).set(drivername="postgresql+psycopg").render_as_string(hide_password=False)


def libpq_url(url: str) -> str:
    """Plain postgresql:// URL for psycopg.connect()."""
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


def passwords_from(settings: Settings) -> dict[str, str]:
    """Map each LOGIN role to its password from .env."""
    return {
        "relay_app": settings.relay_app_password.get_secret_value(),
        "relay_readonly": settings.relay_readonly_password.get_secret_value(),
        "relay_tools": settings.relay_tools_password.get_secret_value(),
        "relay_approver": settings.relay_approver_password.get_secret_value(),
    }


def role_statements(passwords: dict[str, str], existing: Iterable[str]) -> list[sql.Composed]:
    """Statements that bring roles to the designed state. Pure: no I/O."""
    present = set(existing)
    statements: list[sql.Composed] = []
    for role in RUNTIME_LOGIN_ROLES:
        template = (
            "ALTER ROLE {} WITH LOGIN PASSWORD {}"
            if role in present
            else "CREATE ROLE {} LOGIN PASSWORD {}"
        )
        statements.append(
            sql.SQL(template).format(sql.Identifier(role), sql.Literal(passwords[role]))
        )
    executor_template = (
        "ALTER ROLE {} WITH NOLOGIN" if EXECUTOR_ROLE in present else "CREATE ROLE {} NOLOGIN"
    )
    statements.append(sql.SQL(executor_template).format(sql.Identifier(EXECUTOR_ROLE)))
    statements.append(sql.Composed([sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC")]))
    statements.extend(
        sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(role))
        for role in RUNTIME_LOGIN_ROLES
    )
    return statements


def ensure_roles(owner_url: str, passwords: dict[str, str]) -> None:
    """Create missing roles, re-apply passwords, and lock down schema public."""
    all_roles = [*RUNTIME_LOGIN_ROLES, EXECUTOR_ROLE]
    with psycopg.connect(libpq_url(owner_url), autocommit=True) as conn:
        rows = conn.execute(
            "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)", (all_roles,)
        ).fetchall()
        for statement in role_statements(passwords, existing=[row[0] for row in rows]):
            conn.execute(statement)


def owner_url_for(settings: Settings, target: str) -> str:
    """Owner URL for 'dev' or 'test'."""
    if target == "dev":
        return settings.owner_database_url.get_secret_value()
    if settings.test_owner_database_url is None:
        raise ConfigError("RELAYOPS_TEST_OWNER_DATABASE_URL is not set")
    return settings.test_owner_database_url.get_secret_value()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m relayops.db.roles")
    parser.add_argument("--target", required=True, choices=("dev", "test"))
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        ensure_roles(owner_url_for(settings, args.target), passwords_from(settings))
    except ConfigError as exc:
        print(f"config error: {exc}")
        return 1
    print(f"roles ensured on {args.target}: {', '.join([*RUNTIME_LOGIN_ROLES, EXECUTOR_ROLE])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

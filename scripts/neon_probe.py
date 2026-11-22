"""Check that the Neon test database supports every Postgres feature design §6 relies on.

Runs as the Neon owner against the TEST database only, under the same conditions
migration 0001 creates (CREATE on schema public revoked from PUBLIC). Creates throwaway
objects named probe_*, then removes them. Writes a PASS/FAIL line per capability to
reports/phase1/neon_probe.txt. Exit code 0 only if every check passes.
"""

import secrets
from collections.abc import Callable
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

from relayops.core.config import load_settings, role_url

REPORT_PATH = Path("reports/phase1/neon_probe.txt")
SCHEMA = "probe_relay"
LOGIN_ROLE = "probe_login"
NOLOGIN_ROLE = "probe_nologin"


def libpq_url(url: str) -> str:
    """psycopg wants a plain postgresql:// URL, not SQLAlchemy's +psycopg form."""
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


def run_check(name: str, check: Callable[[], str], results: list[str]) -> bool:
    """Run one capability check and record PASS/FAIL with a short detail."""
    try:
        detail = check()
    except psycopg.Error as exc:
        results.append(f"FAIL {name}: {type(exc).__name__}: {str(exc).splitlines()[0]}")
        return False
    results.append(f"PASS {name}: {detail}")
    return True


def probe(owner_url: str) -> list[str]:
    """Run every check in order; later checks depend on objects made by earlier ones."""
    password = secrets.token_urlsafe(32)
    login_url = libpq_url(role_url(owner_url, LOGIN_ROLE, password))
    results: list[str] = []

    with psycopg.connect(libpq_url(owner_url), autocommit=True) as owner:

        def server_info() -> str:
            row = owner.execute("SELECT current_user, version()").fetchone()
            assert row is not None
            return f"owner={row[0]}; {str(row[1]).split(',')[0]}"

        def vector_extension() -> str:
            owner.execute("CREATE EXTENSION IF NOT EXISTS vector")
            row = owner.execute(
                "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
            ).fetchone()
            assert row is not None
            return f"pgvector {row[0]}"

        def revoke_public_create() -> str:
            owner.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            return "CREATE on schema public revoked from PUBLIC"

        def create_roles() -> str:
            owner.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(LOGIN_ROLE), sql.Literal(password)
                )
            )
            owner.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(NOLOGIN_ROLE)))
            return "LOGIN role with token_urlsafe(32) password and NOLOGIN role created"

        def login_as_new_role() -> str:
            with psycopg.connect(login_url, autocommit=True) as conn:
                row = conn.execute("SELECT current_user").fetchone()
            assert row is not None
            return f"connected as {row[0]}"

        def not_neon_superuser() -> str:
            row = owner.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'neon_superuser')"
            ).fetchone()
            assert row is not None
            if not row[0]:
                return "no neon_superuser role on this server"
            member = owner.execute(
                "SELECT pg_has_role(%s, 'neon_superuser', 'MEMBER')", (LOGIN_ROLE,)
            ).fetchone()
            assert member is not None
            if member[0]:
                raise psycopg.errors.InsufficientPrivilege(
                    "SQL-created role is a member of neon_superuser"
                )
            return "SQL-created role is not a member of neon_superuser"

        def security_definer_owned_by_nologin() -> str:
            schema, fn = sql.Identifier(SCHEMA), sql.Identifier(SCHEMA, "whoami")
            nologin, login = sql.Identifier(NOLOGIN_ROLE), sql.Identifier(LOGIN_ROLE)
            owner.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            owner.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA {} TO {}").format(schema, nologin))
            owner.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema, login))
            owner.execute(
                sql.SQL(
                    "CREATE FUNCTION {}() RETURNS text LANGUAGE sql SECURITY DEFINER "
                    "SET search_path = pg_catalog AS 'SELECT current_user::text'"
                ).format(fn)
            )
            # PG16+: the owner must be able to SET ROLE to the new owner. Grant it explicitly.
            owner.execute(sql.SQL("GRANT {} TO current_user").format(nologin))
            owner.execute(sql.SQL("ALTER FUNCTION {}() OWNER TO {}").format(fn, nologin))
            owner.execute(sql.SQL("REVOKE ALL ON FUNCTION {}() FROM PUBLIC").format(fn))
            owner.execute(sql.SQL("GRANT EXECUTE ON FUNCTION {}() TO {}").format(fn, login))
            with psycopg.connect(login_url, autocommit=True) as conn:
                row = conn.execute(sql.SQL("SELECT {}()").format(fn)).fetchone()
            assert row is not None
            if row[0] != NOLOGIN_ROLE:
                raise psycopg.errors.InsufficientPrivilege(f"function ran as {row[0]}")
            return f"called by {LOGIN_ROLE}, ran as {row[0]}"

        def truncate_trigger_and_identity_insert() -> str:
            table = sql.Identifier(SCHEMA, "t")
            reject = sql.Identifier(SCHEMA, "reject_change")
            owner.execute(
                sql.SQL(
                    "CREATE TABLE {} (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, v text)"
                ).format(table)
            )
            owner.execute(
                sql.SQL(
                    "CREATE FUNCTION {}() RETURNS trigger LANGUAGE plpgsql AS "
                    "$$BEGIN RAISE EXCEPTION 'probe table is append-only'; END$$"
                ).format(reject)
            )
            owner.execute(
                sql.SQL(
                    "CREATE TRIGGER no_truncate BEFORE TRUNCATE ON {} "
                    "FOR EACH STATEMENT EXECUTE FUNCTION {}()"
                ).format(table, reject)
            )
            owner.execute(
                sql.SQL("GRANT SELECT, INSERT ON {} TO {}").format(
                    table, sql.Identifier(LOGIN_ROLE)
                )
            )
            with psycopg.connect(login_url, autocommit=True) as conn:
                conn.execute(sql.SQL("INSERT INTO {} (v) VALUES ('x')").format(table))
            try:
                owner.execute(sql.SQL("TRUNCATE {}").format(table))
            except psycopg.errors.RaiseException:
                return "INSERT with only INSERT grant ok; owner TRUNCATE blocked by trigger"
            raise psycopg.errors.InsufficientPrivilege("TRUNCATE was not blocked")

        checks: list[tuple[str, Callable[[], str]]] = [
            ("server", server_info),
            ("pgvector extension", vector_extension),
            ("revoke CREATE on public", revoke_public_create),
            ("create LOGIN and NOLOGIN roles", create_roles),
            ("log in as SQL-created role", login_as_new_role),
            ("SQL-created role not neon_superuser", not_neon_superuser),
            ("SECURITY DEFINER owned by NOLOGIN role", security_definer_owned_by_nologin),
            ("TRUNCATE trigger + identity insert", truncate_trigger_and_identity_insert),
        ]
        try:
            for name, check in checks:
                if not run_check(name, check, results):
                    break
        finally:
            cleanup(owner)
    return results


def cleanup(owner: psycopg.Connection[tuple[object, ...]]) -> None:
    """Remove every probe object; ignore objects that were never created."""
    owner.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(SCHEMA)))
    for role in (LOGIN_ROLE, NOLOGIN_ROLE):
        owner.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))


def main() -> int:
    settings = load_settings()
    if settings.test_owner_database_url is None:
        print("RELAYOPS_TEST_OWNER_DATABASE_URL is not set; the probe only runs on the test DB.")
        return 1
    results = probe(settings.test_owner_database_url.get_secret_value())
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(results) + "\n", encoding="utf-8")
    print("\n".join(results))
    all_passed = len(results) == 8 and all(line.startswith("PASS") for line in results)
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

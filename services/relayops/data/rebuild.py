"""Rebuild a database from migrations and reload the fixture data.

Destructive: it drops every table. Dev needs --yes; test goes through the same
guard the integration suite uses.
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

from relayops.core.config import ConfigError, Settings, load_settings
from relayops.data.fixtures import build_population
from relayops.data.load import db_checksum, load_dataset
from relayops.data.scenarios import add_scenarios
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import ensure_roles, owner_url_for, passwords_from
from relayops.db.safety import unsafe_test_database_reason

REPO_ROOT = Path(__file__).resolve().parents[3]
# Dev keeps the audit trail (0001, 0002); only operational tables (0003) are rebuilt.
DEV_DOWNGRADE_TARGET = "0002"


class UnsafeTarget(Exception):
    """The configured target database must not be rebuilt."""


def run_alembic(target: str, *args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-x", f"target={target}", *args],
        cwd=REPO_ROOT,
        check=True,
    )


def rebuild(settings: Settings, target: str) -> tuple[dict[str, int], float, str]:
    """Return (row counts, load seconds, database checksum)."""
    owner_url = owner_url_for(settings, target)
    if target == "test":
        unsafe = unsafe_test_database_reason(
            settings.owner_database_url.get_secret_value(), owner_url
        )
        if unsafe is not None:
            raise UnsafeTarget(unsafe)
    ensure_roles(owner_url, passwords_from(settings))
    run_alembic(target, "downgrade", DEV_DOWNGRADE_TARGET if target == "dev" else "base")
    run_alembic(target, "upgrade", "head")

    engine = create_engine_for(psycopg_url(owner_url))
    try:
        started = time.monotonic()
        counts = load_dataset(engine, add_scenarios(build_population()))
        seconds = time.monotonic() - started
        return counts, seconds, db_checksum(engine)
    finally:
        engine.dispose()


def rebuild_test_database() -> str:
    """Rebuild the test database; returns its checksum. Used by integration tests."""
    return rebuild(load_settings(), "test")[2]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m relayops.data.rebuild")
    parser.add_argument("--target", required=True, choices=("dev", "test"))
    parser.add_argument("--yes", action="store_true", help="confirm rebuilding the dev database")
    args = parser.parse_args(argv)
    if args.target == "dev" and not args.yes:
        print("Refusing to rebuild dev: pass --yes to confirm.", file=sys.stderr)
        return 2
    try:
        counts, seconds, checksum = rebuild(load_settings(), args.target)
    except (ConfigError, UnsafeTarget) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name, count in counts.items():
        print(f"{name}: {count}")
    print(f"load seconds: {seconds:.1f}")
    print(f"db checksum: {checksum}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Print server and pgvector versions for the dev and test databases."""

import psycopg
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from relayops.core.config import ConfigError, load_settings
from relayops.db.engine import DatabaseUnavailable, create_engine_for, ping, psycopg_url


def describe(engine: Engine) -> dict[str, str]:
    """Return Postgres server version and pgvector version."""
    with engine.connect() as conn:
        version = conn.execute(text("SHOW server_version")).scalar_one()
        vector = conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ).scalar_one_or_none()
    return {"server_version": str(version), "pgvector": vector or "not installed"}


def main() -> int:
    """Check each configured database. Never prints URLs or passwords."""
    try:
        settings = load_settings()
        targets = [("dev", settings.owner_database_url.get_secret_value())]
        if settings.test_owner_database_url is not None:
            targets.append(("test", settings.test_owner_database_url.get_secret_value()))
        for label, url in targets:
            engine = create_engine_for(psycopg_url(url))
            ping(engine)
            info = describe(engine)
            print(f"{label}: postgres {info['server_version']}, pgvector {info['pgvector']}")
    except ConfigError as exc:
        print(f"config error: {exc}")
        return 1
    except (DatabaseUnavailable, OperationalError, psycopg.OperationalError):
        print("database unavailable")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

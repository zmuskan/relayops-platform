"""Database engine factory and liveness check."""

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import InterfaceError, OperationalError


class DatabaseUnavailable(Exception):
    """The database could not be reached."""


def psycopg_url(url: str) -> str:
    """SQLAlchemy URL using the psycopg 3 driver."""
    return make_url(url).set(drivername="postgresql+psycopg").render_as_string(hide_password=False)


def libpq_url(url: str) -> str:
    """Plain postgresql:// URL for psycopg.connect()."""
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


def create_engine_for(url: str, statement_timeout_ms: int | None = None) -> Engine:
    """Neon sleeps when idle: pre-ping drops dead connections, timeout stops hangs.

    `statement_timeout_ms` makes the server cancel a slow or lock-blocked statement.
    """
    connect_args: dict[str, object] = {"connect_timeout": 10}
    if statement_timeout_ms is not None:
        connect_args["options"] = f"-c statement_timeout={int(statement_timeout_ms)}"
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


def ping(engine: Engine) -> None:
    """Run SELECT 1; raise DatabaseUnavailable if the server cannot be reached."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except (OperationalError, InterfaceError) as exc:
        raise DatabaseUnavailable(str(exc)) from exc

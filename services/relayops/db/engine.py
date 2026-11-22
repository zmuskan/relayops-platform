"""Database engine factory and liveness check."""

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import InterfaceError, OperationalError


class DatabaseUnavailable(Exception):
    """The database could not be reached."""


def create_engine_for(url: str) -> Engine:
    """Neon sleeps when idle: pre-ping drops dead connections, timeout stops hangs."""
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 10})


def ping(engine: Engine) -> None:
    """Run SELECT 1; raise DatabaseUnavailable if the server cannot be reached."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except (OperationalError, InterfaceError) as exc:
        raise DatabaseUnavailable(str(exc)) from exc

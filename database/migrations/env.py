"""Alembic environment: online migrations only, as the Neon owner, on an explicit target.

The engine is built directly from Settings rather than via config.set_main_option,
because configparser interpolation breaks on '%' in URL-encoded passwords.
"""

from logging.config import fileConfig

from alembic import context

from relayops.core.config import load_settings
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import owner_url_for

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def target_database() -> str:
    target = context.get_x_argument(as_dictionary=True).get("target")
    if target not in ("dev", "test"):
        raise SystemExit("Refusing to migrate: pass -x target=dev or -x target=test")
    return target


def run_migrations_online() -> None:
    url = psycopg_url(owner_url_for(load_settings(), target_database()))
    engine = create_engine_for(url)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=None)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    raise SystemExit(
        "Offline (--sql) migrations are disabled. Run: python tasks.py migrate --target dev|test"
    )
run_migrations_online()

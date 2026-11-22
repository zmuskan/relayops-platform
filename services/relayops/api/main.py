"""Process entry point. Run: uvicorn --factory relayops.api.main:build_app"""

from fastapi import FastAPI

from relayops.api.app import create_app
from relayops.core.config import load_settings, role_url
from relayops.core.logging import setup_logging
from relayops.db.engine import create_engine_for, ping


def build_app() -> FastAPI:
    """Wire settings and a relay_app engine into the app; nothing is built at import time."""
    settings = load_settings()
    setup_logging(settings.log_level)
    url = role_url(
        settings.owner_database_url.get_secret_value(),
        "relay_app",
        settings.relay_app_password.get_secret_value(),
    )
    engine = create_engine_for(url)
    return create_app(lambda: ping(engine))

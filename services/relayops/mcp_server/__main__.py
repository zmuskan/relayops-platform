"""Server process. Its only database credential is the `relay_tools` URL from its environment.

Start it with `python tasks.py mcp-server` (relayops.mcp_server.launch).
"""

import sys

from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from relayops.core.config import ENV_PREFIX
from relayops.core.logging import setup_logging
from relayops.db.engine import create_engine_for
from relayops.mcp_server.server import build_server
from relayops.rag.factory import build_retriever, load_rag_config

# Well below the gateway's timeout: when that one fires, nothing is still running here.
STATEMENT_TIMEOUT_MS = 10_000


class McpServerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore", env_file=None)

    tools_database_url: SecretStr
    log_level: str = "INFO"


def main() -> int:
    try:
        settings = McpServerSettings()
    except ValidationError:
        # No details: pydantic would print the values it was given.
        print(f"{ENV_PREFIX}TOOLS_DATABASE_URL is not set; use mcp-server", file=sys.stderr)
        return 1
    setup_logging(settings.log_level)  # stderr: stdout carries the protocol
    engine = create_engine_for(
        settings.tools_database_url.get_secret_value(), statement_timeout_ms=STATEMENT_TIMEOUT_MS
    )
    retriever = build_retriever(engine, load_rag_config())
    try:
        build_server(engine, retriever.retrieve).run("stdio")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Start the MCP server process with the least it needs.

Settings hold every credential; the child gets only the `relay_tools` URL. The agent uses
`server_parameters` directly; `python tasks.py mcp-server` is for MCP Inspector.
"""

import os
import subprocess
import sys

from mcp.client.stdio import StdioServerParameters, get_default_environment

from relayops.core.config import (
    ENV_PREFIX,
    ConfigError,
    Settings,
    load_ml_settings,
    load_settings,
    role_url,
)

# Needed to find or download the retrieval models. None of these holds a database secret.
PASSED_THROUGH = (
    "HF_HUB_DISABLE_XET",
    "HF_HUB_OFFLINE",
    "HTTPS_PROXY",
    "NO_PROXY",
    "REQUESTS_CA_BUNDLE",
    "SSL_CERT_FILE",
)


def server_parameters(settings: Settings, hf_home: str) -> StdioServerParameters:
    url = role_url(
        settings.owner_database_url.get_secret_value(),
        "relay_tools",
        settings.relay_tools_password.get_secret_value(),
    )
    env = {name: os.environ[name] for name in PASSED_THROUGH if name in os.environ}
    env |= {
        f"{ENV_PREFIX}TOOLS_DATABASE_URL": url,
        f"{ENV_PREFIX}LOG_LEVEL": settings.log_level,
        "HF_HOME": hf_home,
    }
    return StdioServerParameters(
        command=sys.executable, args=["-m", "relayops.mcp_server"], env=env
    )


def main() -> int:
    try:
        parameters = server_parameters(load_settings(), str(load_ml_settings().hf_home))
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 1
    env = get_default_environment() | (parameters.env or {})
    return subprocess.run([parameters.command, *parameters.args], env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())

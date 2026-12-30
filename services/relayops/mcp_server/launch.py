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


def server_parameters(settings: Settings, hf_home: str) -> StdioServerParameters:
    url = role_url(
        settings.owner_database_url.get_secret_value(),
        "relay_tools",
        settings.relay_tools_password.get_secret_value(),
    )
    env = {
        f"{ENV_PREFIX}TOOLS_DATABASE_URL": url,
        f"{ENV_PREFIX}LOG_LEVEL": settings.log_level,
        "HF_HOME": hf_home,
        # A download inside a tool call can outlast every timeout and keep the server alive
        # after its client has gone. `python tasks.py rag-models` downloads beforehand.
        "HF_HUB_OFFLINE": "1",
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
    if os.name == "posix":  # become the server: no wrapper that can die and orphan it
        os.execve(parameters.command, [parameters.command, *parameters.args], env)
    return subprocess.run([parameters.command, *parameters.args], env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())

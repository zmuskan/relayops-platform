"""The real MCP server, which dies inside one write. Run: -m tests.integration.dying_server

Arguments: the function of `mcp_server.actions` to die in, and `before` or `after` its commit.
"""

import os
import sys
from typing import Any

from sqlalchemy import event

from relayops.db.engine import create_engine_for
from relayops.mcp_server import actions
from relayops.mcp_server.server import build_server
from tests.integration.agent_world import policies


def main() -> None:
    name, moment = sys.argv[1:]
    engine = create_engine_for(os.environ["RELAYOPS_TOOLS_DATABASE_URL"])
    original = getattr(actions, name)

    def fatal(*args: Any) -> Any:
        result = original(*args)
        if moment == "before":
            os._exit(1)
        # The connection goes back to the pool once its transaction has been committed.
        event.listen(engine, "checkin", lambda *_: os._exit(1))
        return result

    setattr(actions, name, fatal)
    build_server(engine, policies).run("stdio")


if __name__ == "__main__":
    main()

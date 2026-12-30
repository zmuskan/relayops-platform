"""The only way agent code calls an MCP tool.

The gateway belongs to one run. It reads that run's ticket and customer from the database
and adds them to each call, so nothing the model writes can widen the scope. It refuses
tools outside the current stage, and records every call, refused ones included.

Safety-critical: lead engineer only (AGENTS.md §5).
"""

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import anyio
import anyio.to_thread
from mcp import Client
from mcp.shared.exceptions import ConnectionClosedError, MCPError, RequestTimeoutError
from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError
from sqlalchemy import Engine, insert, select

from relayops.agent.allow_list import (
    INJECTED,
    INVESTIGATE,
    SCOPE_ARGUMENTS,
    STAGE_TOOLS,
    is_allowed,
)
from relayops.core.json_safe import json_safe, loggable
from relayops.db.tables import agent_runs, tickets, tool_invocations

logger = logging.getLogger(__name__)

# Longer than the server's statement timeout, and enough to load the cached models on first search.
CALL_TIMEOUT_SECONDS = 60.0
MAX_NAME_CHARS = 200


class UnknownRun(Exception):
    """There is no such run, so there is no customer to act for."""


@dataclass(frozen=True)
class ToolOutcome:
    """`result` is set only on success.

    After `timeout`, `connection_closed` or `invalid_result` the effect of a write is unknown:
    read the proposal's status before doing anything else, never just repeat the call.
    """

    allowed: bool
    result: dict[str, Any] | None = None
    error: str | None = None


@dataclass(frozen=True)
class ModelTool:
    """A tool as the model sees it: without the arguments that only code may set."""

    name: str
    description: str
    input_schema: dict[str, Any]


def _error_text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent)) or "tool error"


def _without_scope(tool: str, schema: Mapping[str, Any]) -> dict[str, Any]:
    hidden = INJECTED[tool]
    return {
        **schema,
        "properties": {k: v for k, v in schema.get("properties", {}).items() if k not in hidden},
        "required": [name for name in schema.get("required", []) if name not in hidden],
        "additionalProperties": False,
    }


class ToolGateway:
    """Create with `for_run`. Holds the run's scope and a connected MCP client."""

    def __init__(self, app_engine: Engine, client: Client, scope: Mapping[str, Any]) -> None:
        self._engine = app_engine
        self._client = client
        self._scope = dict(scope)

    @classmethod
    async def for_run(cls, app_engine: Engine, client: Client, run_id: UUID) -> "ToolGateway":
        def load() -> dict[str, Any]:
            with app_engine.connect() as conn:
                row = conn.execute(
                    select(tickets.c.id, tickets.c.customer_id)
                    .join(agent_runs, agent_runs.c.ticket_id == tickets.c.id)
                    .where(agent_runs.c.id == run_id)
                ).one_or_none()
            if row is None:
                raise UnknownRun(f"run {run_id} does not exist")
            return {"run_id": str(run_id), "ticket_id": row.id, "customer_id": row.customer_id}

        return cls(app_engine, client, await anyio.to_thread.run_sync(load))

    async def model_tools(self) -> list[ModelTool]:
        """What to offer the model: the investigation tools only."""
        listed = await self._client.list_tools()
        return [
            ModelTool(t.name, t.description or "", _without_scope(t.name, t.input_schema))
            for t in listed.tools
            if t.name in STAGE_TOOLS[INVESTIGATE]
        ]

    async def call(self, stage: str, tool: str, arguments: Mapping[str, Any]) -> ToolOutcome:
        """Call `tool` for this run. Never raises for a refusal or a failed tool."""
        started_at, started = datetime.now(UTC), time.monotonic()
        sent = dict(arguments)
        outcome = ToolOutcome(allowed=True, error="cancelled")  # replaced unless cancelled
        try:
            if not is_allowed(stage, tool):
                outcome = ToolOutcome(allowed=False, error="tool_not_allowed")
            elif SCOPE_ARGUMENTS & sent.keys():
                outcome = ToolOutcome(allowed=False, error="scope_argument_supplied")
            else:
                sent |= {name: self._scope[name] for name in INJECTED[tool]}
                outcome = await self._send(tool, sent)
        finally:
            duration_ms = round((time.monotonic() - started) * 1000)
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(
                    self._record, stage, tool, sent, outcome, started_at, duration_ms
                )
        return outcome

    async def _send(self, tool: str, arguments: dict[str, Any]) -> ToolOutcome:
        try:
            result = await self._client.call_tool(
                tool, arguments, read_timeout_seconds=CALL_TIMEOUT_SECONDS
            )
        except RequestTimeoutError:
            return ToolOutcome(allowed=True, error="timeout")
        except ConnectionClosedError:
            return ToolOutcome(allowed=True, error="connection_closed")
        except MCPError as exc:
            return ToolOutcome(allowed=True, error=exc.message)
        except (ValidationError, RuntimeError):  # the SDK's errors for a malformed answer
            logger.exception("tool %s returned an invalid result", tool)
            return ToolOutcome(allowed=True, error="invalid_result")
        if result.is_error:
            return ToolOutcome(allowed=True, error=_error_text(result))
        return ToolOutcome(allowed=True, result=result.structured_content)

    def _record(
        self,
        stage: str,
        tool: str,
        arguments: dict[str, Any],
        outcome: ToolOutcome,
        started_at: datetime,
        duration_ms: int,
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                insert(tool_invocations).values(
                    run_id=UUID(self._scope["run_id"]),
                    stage=json_safe(stage)[:MAX_NAME_CHARS],
                    tool=json_safe(tool)[:MAX_NAME_CHARS],
                    input=loggable(arguments),
                    output=json_safe(outcome.result),
                    allowed=outcome.allowed,
                    error=json_safe(outcome.error),
                    started_at=started_at,
                    duration_ms=duration_ms,
                )
            )

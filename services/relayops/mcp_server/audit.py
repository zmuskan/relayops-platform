"""One `audit_events` row for every tool call, resource read and prompt the server handles.

This runs before the SDK validates anything, so unknown tools and malformed arguments are
recorded too. It is independent of the client: calls from MCP Inspector are audited as well.
"""

import time
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import anyio
import anyio.to_thread
from mcp.server.context import CallNext, HandlerResult, ServerMiddleware, ServerRequestContext
from mcp.shared.exceptions import MCPError
from mcp.types import INTERNAL_ERROR
from pydantic import BaseModel
from sqlalchemy import Engine, insert
from sqlalchemy.exc import SQLAlchemyError

from relayops.core.json_safe import json_safe, loggable
from relayops.db.tables import audit_events

AUDITED = {
    "tools/call": ("mcp.tool_call", "name"),
    "resources/read": ("mcp.resource_read", "uri"),
    "prompts/get": ("mcp.prompt_get", "name"),
}
MAX_TARGET_CHARS = 200


def _run_id(arguments: object) -> UUID | None:
    """The run an action tool acts for; None for reads, which carry no run id."""
    value = arguments.get("run_id") if isinstance(arguments, Mapping) else None
    try:
        return UUID(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _failed(result: HandlerResult) -> bool:
    """A tool failure arrives as a normal result with an error flag, not as an exception."""
    if isinstance(result, BaseModel):
        return bool(getattr(result, "is_error", False))
    return bool(result and result.get("isError"))


def audit_middleware(engine: Engine) -> ServerMiddleware[Any]:
    """If the row cannot be written, the caller gets an error instead of the data.

    For a tool that writes, that error means "outcome unknown": the effect may be committed.
    """

    def record(event_type: str, run_id: UUID | None, payload: dict[str, Any]) -> None:
        with engine.begin() as conn:
            conn.execute(
                insert(audit_events).values(
                    run_id=run_id, actor="mcp_server", event_type=event_type, payload=payload
                )
            )

    async def audit(ctx: ServerRequestContext[Any, Any], call_next: CallNext) -> HandlerResult:
        if ctx.method not in AUDITED:
            return await call_next(ctx)
        event_type, target_key = AUDITED[ctx.method]
        params = ctx.params if isinstance(ctx.params, Mapping) else {}
        arguments = params.get("arguments")
        started = time.monotonic()
        failed = True  # stays true if the handler raises or is cancelled
        try:
            result = await call_next(ctx)
            failed = _failed(result)
        finally:
            payload = {
                "target": json_safe(str(params.get(target_key)))[:MAX_TARGET_CHARS],
                "arguments": loggable(arguments),
                "outcome": "error" if failed else "ok",
                "duration_ms": round((time.monotonic() - started) * 1000),
            }
            with anyio.CancelScope(shield=True):
                try:
                    await anyio.to_thread.run_sync(record, event_type, _run_id(arguments), payload)
                except SQLAlchemyError as exc:
                    raise MCPError(INTERNAL_ERROR, "call not audited; outcome unknown") from exc
        return result

    return audit

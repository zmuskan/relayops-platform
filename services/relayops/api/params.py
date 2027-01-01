"""Types shared by the endpoints."""

from typing import Annotated, Literal

from fastapi import Path, Query

from relayops.mcp_server.schemas import MAX_BIGINT

RowId = Annotated[int, Path(ge=1, le=MAX_BIGINT)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=MAX_BIGINT)]

TicketStatus = Literal[
    "open", "investigating", "awaiting_approval", "awaiting_customer", "escalated", "resolved"
]
RunStatus = Literal["running", "awaiting_approval", "completed", "escalated", "failed"]

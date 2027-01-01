"""LangGraph's Postgres checkpointer, adapted to how RelayOps runs it.

The library's async saver needs an event loop that psycopg's async mode supports. On
Windows that loop cannot start child processes, and the agent starts the MCP server as one.
So the sync saver is used, each call in a worker thread.

Tables come from migration 0008, never from the library's `setup()`.
"""

from collections.abc import AsyncIterator, Sequence
from typing import Any

import anyio.to_thread
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from relayops.agent.state import STATE_TYPES
from relayops.db.engine import libpq_url

CONNECT_TIMEOUT_SECONDS = 10


class ThreadedPostgresSaver(PostgresSaver):
    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return await anyio.to_thread.run_sync(self.get_tuple, config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        def read() -> list[CheckpointTuple]:
            return list(self.list(config, filter=filter, before=before, limit=limit))

        for item in await anyio.to_thread.run_sync(read):
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await anyio.to_thread.run_sync(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await anyio.to_thread.run_sync(self.put_writes, config, writes, task_id, task_path)


def serializer() -> JsonPlusSerializer:
    """Only our own state types are rebuilt; the default would import whatever is named."""
    return JsonPlusSerializer(
        allowed_msgpack_modules=[(t.__module__, t.__qualname__) for t in STATE_TYPES]
    )


def checkpoint_pool(
    app_url: str,
) -> tuple[ConnectionPool[Connection[DictRow]], ThreadedPostgresSaver]:
    """A saver logged in as `relay_app`, and its pool. Use the pool as a context manager."""
    pool: ConnectionPool[Connection[DictRow]] = ConnectionPool(
        libpq_url(app_url),
        # What PostgresSaver requires of its connections (its `from_conn_string` sets the same).
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "connect_timeout": CONNECT_TIMEOUT_SECONDS,
        },
        min_size=0,
        max_size=4,
        timeout=CONNECT_TIMEOUT_SECONDS,
        check=ConnectionPool.check_connection,
        open=False,
    )
    return pool, ThreadedPostgresSaver(pool, serde=serializer())

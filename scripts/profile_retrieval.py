"""Count the network round trips of one retrieval, through a TCP proxy that adds delay.

Explains the Phase 4 latency (backlog P4-R01) without a remote database: every message the
client sends and waits on costs one round trip to Neon. Uses fake models, so only database
time is measured. Re-ingests the TEST database. Run: `uv run python scripts/profile_retrieval.py`
with RELAYOPS_* set.
"""

import asyncio
import contextlib
import threading
import time

from sqlalchemy.engine import make_url

from relayops.core.config import load_settings, role_url
from relayops.db import migrate
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import owner_url_for
from relayops.db.safety import unsafe_test_database_reason
from relayops.ingestion.documents import load_documents
from relayops.ingestion.embedder import FakeEmbedder
from relayops.ingestion.ingest import CORPUS_DIR, ingest
from relayops.rag.rerank import FakeReranker
from relayops.rag.retrieve import Method, Retriever

PROXY_PORT = 6543
DELAY_SECONDS = 0.06
WARMUP_QUERIES = 8  # past psycopg's prepare threshold, so every query looks the same
METHODS: tuple[Method, ...] = ("vector", "bm25", "hybrid", "hybrid_rerank")


class DelayProxy:
    """Forwards to Postgres, delaying and counting each client message (holds the count)."""

    def __init__(self, host: str, port: int) -> None:
        self.messages = 0
        self._target = (host, port)

    async def _pipe(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, from_client: bool
    ) -> None:
        while data := await reader.read(65536):
            if from_client:
                self.messages += 1
                await asyncio.sleep(DELAY_SECONDS)
            writer.write(data)
            await writer.drain()
        writer.close()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        up_reader, up_writer = await asyncio.open_connection(*self._target)
        with contextlib.suppress(ConnectionError):
            await asyncio.gather(
                self._pipe(reader, up_writer, True), self._pipe(up_reader, writer, False)
            )

    async def _serve(self) -> None:
        server = await asyncio.start_server(self._handle, "127.0.0.1", PROXY_PORT)
        await server.serve_forever()

    def start(self) -> None:
        threading.Thread(target=lambda: asyncio.run(self._serve()), daemon=True).start()
        time.sleep(0.5)


def main() -> None:
    settings = load_settings()
    owner_url = owner_url_for(settings, "test")
    unsafe = unsafe_test_database_reason(owner_url_for(settings, "dev"), owner_url)
    if unsafe is not None:
        raise SystemExit(f"Refusing to re-ingest the test database: {unsafe}")
    parsed = make_url(owner_url)
    proxy = DelayProxy(parsed.host or "localhost", parsed.port or 5432)
    proxy.start()
    proxied = parsed.set(host="127.0.0.1", port=PROXY_PORT).render_as_string(hide_password=False)
    owner = create_engine_for(psycopg_url(owner_url))
    password = settings.relay_readonly_password.get_secret_value()
    readonly = create_engine_for(role_url(proxied, "relay_readonly", password))
    try:
        with migrate.test_database_lock(owner):
            ingest(owner, load_documents(CORPUS_DIR), FakeEmbedder())
            retriever = Retriever(readonly, FakeEmbedder(), FakeReranker(), min_score=0.0)
            print(f"added delay per round trip: {DELAY_SECONDS * 1000:.0f} ms")
            for method in METHODS:
                for _ in range(WARMUP_QUERIES):
                    retriever.retrieve("UPI limit per day", method)
                proxy.messages = 0
                started = time.perf_counter()
                retriever.retrieve("UPI limit per day", method)
                elapsed = (time.perf_counter() - started) * 1000
                print(f"{method}: {proxy.messages} round trips, {elapsed:.0f} ms")
    finally:
        readonly.dispose()
        owner.dispose()


if __name__ == "__main__":
    main()

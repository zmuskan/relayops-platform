"""The API that the browser tests use (apps/web/e2e). Run: python -m tests.end_to_end.server

Everything is real except what a clean machine does not have: the language model is the offline
one, the intent classifier is scripted, and the policy search returns fixed sections. Database,
roles, approval gate, MCP server and graph are the product's own.

It REBUILDS the test database when it starts, under the same checks and the same lock as the
integration tests. The lock is held while it runs, so the two cannot disturb each other.
"""

import argparse
from collections.abc import Iterator
from contextlib import contextmanager

import uvicorn
from sqlalchemy import Engine

from relayops.agent.checkpoints import checkpoint_pool
from relayops.core.config import Settings, load_settings, role_url
from relayops.data.fixtures import build_population
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.data.load import load_dataset
from relayops.data.scenarios import add_scenarios
from relayops.db import migrate
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import ensure_roles, passwords_from
from relayops.db.safety import unsafe_test_database_reason
from relayops.ingestion.documents import load_documents
from relayops.ingestion.embedder import FakeEmbedder
from relayops.ingestion.ingest import CORPUS_DIR, ingest
from relayops.ml.inference import Prediction
from relayops.rag.retrieve import RetrievalResult, RetrievedChunk
from tests.integration.agent_world import World
from tests.integration.bank import Bank

# What the scripted classifier says to a ticket with these words. The first entry copies the
# trained model's recorded mistake on the example ticket (reports/phase6): wrong and uncertain.
SCRIPT = {
    "the recipient hasn't received it": ("transaction_charged_twice", 0.349),
    "NEFT": ("failed_transfer", 0.95),
    "IMPS": ("pending_transfer", 0.95),
    "charged twice": ("transaction_charged_twice", 0.95),
    "card stopped working": ("card_not_working", 0.95),
    "nothing arrived": ("transfer_not_received_by_recipient", 0.95),
    "don't recognise": ("card_payment_not_recognised", 0.95),
}
THRESHOLD = 0.676

SECTIONS = ("Manual reversal proposal", "Scope and status")


class UnsafeDatabase(Exception):
    """The configured test database might not be a test database."""


def classify(text: str) -> Prediction:
    intent, confidence = next(
        (answer for words, answer in SCRIPT.items() if words in text), ("failed_transfer", 0.2)
    )
    return Prediction(
        intent,
        INTENT_WORKFLOWS[intent],
        confidence,
        [(intent, confidence)],
        uncertain=confidence < THRESHOLD,
    )


def search(_: str) -> RetrievalResult:
    chunks = [
        RetrievedChunk(
            chunk_id=str(rank),
            source_id="POL-FAILED-TRANSFER",
            version=1,
            section=section,
            content=section,
            score=1.0 / rank,
            rank=rank,
        )
        for rank, section in enumerate(SECTIONS, start=1)
    ]
    return RetrievalResult(chunks=chunks, sufficient=True, top_score=1.0, method="hybrid_rerank")


@contextmanager
def fresh_database(settings: Settings) -> Iterator[Engine]:
    """The test database with the demo data and the policies, for as long as the block lasts."""
    if settings.test_owner_database_url is None:
        raise UnsafeDatabase("RELAYOPS_TEST_OWNER_DATABASE_URL is not set")
    url = psycopg_url(settings.test_owner_database_url.get_secret_value())
    unsafe = unsafe_test_database_reason(settings.owner_database_url.get_secret_value(), url)
    if unsafe is not None:
        raise UnsafeDatabase(unsafe)
    owner = create_engine_for(url)
    try:
        with migrate.test_database_lock(owner):
            ensure_roles(url, passwords_from(settings))
            migrate.discard_escalations(owner)
            migrate.downgrade("test", "base")
            migrate.upgrade("test")
            load_dataset(owner, add_scenarios(build_population()))
            ingest(owner, load_documents(CORPUS_DIR), FakeEmbedder())
            yield owner
    finally:
        owner.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8010)
    port = parser.parse_args().port
    settings = load_settings()
    passwords = passwords_from(settings)
    with fresh_database(settings) as owner:
        url = owner.url.render_as_string(hide_password=False)

        def role_engine(role: str) -> Engine:
            return create_engine_for(role_url(url, role, passwords[role]))

        pool, saver = checkpoint_pool(role_url(url, "relay_app", passwords["relay_app"]))
        with pool:
            world = World(role_engine, Bank(owner), saver)
            world.use(classify=classify, retrieve=search)
            uvicorn.run(world.application(), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()

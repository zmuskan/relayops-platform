"""The API that the browser tests use (apps/web/e2e). Run: python -m tests.end_to_end.server

Everything is real except what a clean machine does not have: the language model is the offline
one, the intent classifier is scripted, and the policy search returns fixed sections. Database,
roles, approval gate, MCP server and graph are the product's own.

It REBUILDS the test database when it starts, under the same checks and the same lock as the
integration tests. The lock is held while it runs, so the two cannot disturb each other.
"""

import argparse

import uvicorn
from sqlalchemy import Engine

from relayops.agent.checkpoints import checkpoint_pool
from relayops.core.config import load_settings, role_url
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.db.engine import create_engine_for
from relayops.db.roles import passwords_from
from relayops.evaluation.database import fresh_test_database
from relayops.ingestion.embedder import FakeEmbedder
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8010)
    port = parser.parse_args().port
    settings = load_settings()
    passwords = passwords_from(settings)
    with fresh_test_database(settings, FakeEmbedder()) as owner:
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

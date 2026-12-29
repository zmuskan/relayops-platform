"""Adversarial QA, Phase 4: superseded policy, partial knowledge."""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from sqlalchemy import Engine

from relayops.ingestion.documents import DocumentError, PolicyDocument, load_documents
from relayops.ingestion.embedder import FakeEmbedder
from relayops.ingestion.ingest import CORPUS_DIR, ingest
from relayops.rag.rerank import FakeReranker
from relayops.rag.retrieve import RetrievalError, RetrievedChunk, Retriever, vector_search

pytestmark = pytest.mark.integration


def _corpus_with_new_card_version() -> list[PolicyDocument]:
    documents = load_documents(CORPUS_DIR)
    old = next(d for d in documents if d.source_id == "POL-CARD")
    return [d for d in documents if d is not old] + [
        replace(old, superseded_by_version=2),
        replace(old, version=2),
    ]


def test_attack_reingest_mid_query_never_mixes_policy_versions(
    owner_engine: Engine, role_engine: Callable[[str], Engine]
) -> None:
    """Ingestion commits between the vector read and the keyword read of one query."""
    ingest(owner_engine, load_documents(CORPUS_DIR), FakeEmbedder())

    def vector_then_reingest(*args: Any) -> list[RetrievedChunk]:
        hits = vector_search(*args)
        ingest(owner_engine, _corpus_with_new_card_version(), FakeEmbedder())
        return hits

    retriever = Retriever(
        role_engine("relay_readonly"),
        FakeEmbedder(),
        FakeReranker(),
        min_score=0.0,
        vector_fn=vector_then_reingest,
    )

    with pytest.raises(RetrievalError, match="changed"):
        retriever.retrieve("card replacement blocked card", top_k=40)


def test_attack_two_current_versions_are_refused(owner_engine: Engine) -> None:
    documents = load_documents(CORPUS_DIR)
    card = next(d for d in documents if d.source_id == "POL-CARD")

    with pytest.raises(DocumentError):
        ingest(owner_engine, [*documents, replace(card, version=2)], FakeEmbedder())


def test_attack_document_with_no_sections_is_refused(owner_engine: Engine) -> None:
    """A new version with mistyped headings replaces the old one with nothing."""
    documents = _corpus_with_new_card_version()
    empty = [
        replace(d, sections=()) if (d.source_id, d.version) == ("POL-CARD", 2) else d
        for d in documents
    ]

    with pytest.raises(DocumentError):
        ingest(owner_engine, empty, FakeEmbedder())

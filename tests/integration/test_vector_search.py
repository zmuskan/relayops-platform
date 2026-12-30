"""Vector search and the retriever against the test DB as relay_readonly (fake embedder).

No `test_database_lock` here: the session setup already holds it (see test_ingest.py).
"""

from collections.abc import Callable
from dataclasses import replace

import pytest
from sqlalchemy import Engine, text

from relayops.ingestion.documents import load_documents
from relayops.ingestion.embedder import FakeEmbedder
from relayops.ingestion.ingest import CORPUS_DIR, ingest
from relayops.rag.rerank import FakeReranker
from relayops.rag.retrieve import Method, RetrievalError, Retriever, vector_search

pytestmark = pytest.mark.integration

QUERY = "dispute window for a card payment"


@pytest.fixture
def readonly(owner_engine: Engine, role_engine: Callable[[str], Engine]) -> Engine:
    ingest(owner_engine, load_documents(CORPUS_DIR), FakeEmbedder())
    return role_engine("relay_readonly")


def test_vector_search_runs_as_readonly(readonly: Engine) -> None:
    embedder = FakeEmbedder()
    with readonly.connect() as conn:
        hits = vector_search(conn, embedder.embed_query(QUERY), embedder.id, k=5)

    assert len(hits) == 5
    assert [h.rank for h in hits] == [1, 2, 3, 4, 5]
    assert hits[0].score >= hits[-1].score


def test_vector_search_excludes_superseded(readonly: Engine) -> None:
    embedder = FakeEmbedder()
    vec = embedder.embed_query(QUERY)
    with readonly.connect() as conn:
        default = vector_search(conn, vec, embedder.id, k=500)
        everything = vector_search(conn, vec, embedder.id, k=500, include_superseded=True)

    assert not any(h.source_id == "POL-DISPUTE" and h.version == 1 for h in default)
    assert any(h.source_id == "POL-DISPUTE" and h.version == 1 for h in everything)


def test_vector_search_refuses_other_embedder(readonly: Engine) -> None:
    embedder = FakeEmbedder()
    with readonly.connect() as conn, pytest.raises(RetrievalError, match="fake@0"):
        vector_search(conn, embedder.embed_query(QUERY), "other@1")


def test_hindi_query_does_not_crash(readonly: Engine) -> None:
    retriever = Retriever(readonly, FakeEmbedder(), FakeReranker(), min_score=0.0)

    result = retriever.retrieve("मेरा पैसा कट गया लेकिन ट्रांसफर नहीं हुआ", method="hybrid")

    assert result.method == "hybrid"
    assert len(result.chunks) > 0


def test_policy_superseded_after_first_query_disappears_from_a_live_retriever(
    owner_engine: Engine, readonly: Engine
) -> None:
    retriever = Retriever(readonly, FakeEmbedder(), FakeReranker(), min_score=0.0)
    query = "UPI limit per customer per day"
    assert "POL-LIMITS" in {c.source_id for c in retriever.retrieve(query, "bm25").chunks}
    documents = load_documents(CORPUS_DIR)
    retired = [
        replace(d, superseded_by_version=2) if d.source_id == "POL-LIMITS" else d for d in documents
    ]

    ingest(owner_engine, retired, FakeEmbedder())

    methods: tuple[Method, ...] = ("bm25", "hybrid", "hybrid_rerank")
    for method in methods:
        chunks = retriever.retrieve(query, method, top_k=50).chunks
        assert chunks
        assert "POL-LIMITS" not in {c.source_id for c in chunks}


@pytest.mark.parametrize("method", ["vector", "bm25", "hybrid_rerank"])
def test_empty_knowledge_tables_are_an_error_not_a_policy_gap(
    owner_engine: Engine, readonly: Engine, method: Method
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM knowledge_chunks"))
    retriever = Retriever(readonly, FakeEmbedder(), FakeReranker(), min_score=-5.0)

    with pytest.raises(RetrievalError, match="ingest-policies"):
        retriever.retrieve(QUERY, method)

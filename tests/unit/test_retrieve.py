from contextlib import nullcontext
from typing import Any, cast

import numpy as np
import pytest

from relayops.ingestion.embedder import FakeEmbedder
from relayops.rag.rerank import FakeReranker
from relayops.rag.retrieve import (
    MAX_QUERY_CHARS,
    Bm25Index,
    Method,
    RetrievedChunk,
    RetrievedChunkSource,
    Retriever,
)

ROWS = [
    RetrievedChunkSource("1", "POL-DISPUTE", 1, "Window", "dispute window is 30 days", True),
    RetrievedChunkSource("2", "POL-DISPUTE", 2, "Window", "dispute window is 60 days", False),
    RetrievedChunkSource("3", "POL-FEES", 1, "Fees", "monthly fee is 100 rupees", False),
]


def chunk(chunk_id: str, content: str) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id, source_id="S", version=1, section="s", content=content, score=0.0, rank=1
    )


class FakeEngine:
    """Counts connections; the injected search functions never touch the database."""

    def __init__(self) -> None:
        self.connections = 0
        self.options: dict[str, Any] = {}

    def execution_options(self, **options: Any) -> "FakeEngine":
        self.options.update(options)
        return self

    def connect(self) -> Any:
        self.connections += 1
        return nullcontext(None)


class RecordingEmbedder(FakeEmbedder):
    def __init__(self) -> None:
        self.queries: list[str] = []

    def embed_query(self, text: str) -> np.ndarray:
        self.queries.append(text)
        return super().embed_query(text)


def make_retriever(
    reranker: FakeReranker | None = None,
    min_score: float = 0.0,
    embedder: FakeEmbedder | None = None,
    hits: list[RetrievedChunk] | None = None,
    engine: FakeEngine | None = None,
) -> Retriever:
    vector_hits = hits or []
    return Retriever(
        cast(Any, engine or FakeEngine()),
        embedder or FakeEmbedder(),
        reranker or FakeReranker(),
        min_score,
        vector_fn=lambda _conn, _vec, _id, k, _sup: vector_hits[:k],
        bm25_fn=lambda _conn: Bm25Index(ROWS),
    )


def test_bm25_excludes_superseded_by_default() -> None:
    hits = make_retriever().retrieve("dispute window days", method="bm25").chunks

    ids = [c.chunk_id for c in hits]
    assert "2" in ids
    assert "1" not in ids


def test_bm25_includes_superseded_when_asked() -> None:
    result = make_retriever().retrieve("dispute window days", "bm25", include_superseded=True)

    assert {c.chunk_id for c in result.chunks} >= {"1", "2"}


@pytest.mark.parametrize("query", ["", "   \n"])
def test_empty_query_raises(query: str) -> None:
    with pytest.raises(ValueError):
        make_retriever().retrieve(query)


def test_long_query_truncated() -> None:
    embedder = RecordingEmbedder()

    make_retriever(embedder=embedder).retrieve("fee " * 1000, method="hybrid")

    assert len(embedder.queries[0]) <= MAX_QUERY_CHARS


def test_insufficient_when_top_score_below_threshold() -> None:
    hits = [chunk("3", "monthly fee is 100 rupees")]
    retriever = make_retriever(FakeReranker([0.5, 0.2]), min_score=1.0, hits=hits)

    result = retriever.retrieve("monthly fee")

    assert result.sufficient is False
    assert result.top_score == pytest.approx(0.5)


def test_sufficient_when_top_score_meets_threshold() -> None:
    hits = [chunk("3", "monthly fee is 100 rupees")]

    result = make_retriever(FakeReranker([2.0, 1.0]), min_score=1.0, hits=hits).retrieve("fee")

    assert result.sufficient is True


def test_top_k_respected() -> None:
    result = make_retriever().retrieve("dispute window fee days", "bm25", top_k=1)

    assert len(result.chunks) == 1


@pytest.mark.parametrize("method", ["vector", "bm25", "hybrid", "hybrid_rerank"])
def test_no_chunks_is_never_sufficient(method: Method) -> None:
    result = make_retriever(min_score=-5.0).retrieve("zzzz qqqq", method=method)

    assert result.chunks == []
    assert result.sufficient is False
    assert result.top_score is None


def test_bm25_drops_chunks_sharing_no_word_with_the_query() -> None:
    hits = Bm25Index(ROWS).search("monthly", include_superseded=True)

    assert [h.chunk_id for h in hits] == ["3"]


def test_bm25_keeps_a_match_whose_word_has_zero_idf() -> None:
    # BM25Okapi scores a word found in exactly half the chunks as 0; it is still a match.
    rows = [ROWS[1], ROWS[2]]

    hits = Bm25Index(rows).search("dispute")

    assert [(h.chunk_id, h.score) for h in hits] == [("2", 0.0)]


def test_hybrid_reads_the_corpus_fresh_on_one_autocommit_connection() -> None:
    engine = FakeEngine()
    retriever = make_retriever(engine=engine)

    retriever.retrieve("monthly fee", method="hybrid")
    retriever.retrieve("monthly fee", method="hybrid")

    assert engine.connections == 2  # one per query, nothing cached between queries
    assert engine.options == {"isolation_level": "AUTOCOMMIT"}

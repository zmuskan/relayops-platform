from typing import Any, cast

import numpy as np
import pytest

from relayops.ingestion.embedder import FakeEmbedder
from relayops.rag.rerank import FakeReranker
from relayops.rag.retrieve import (
    MAX_QUERY_CHARS,
    Bm25Index,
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
) -> Retriever:
    vector_hits = hits or []
    return Retriever(
        cast(Any, None),
        embedder or FakeEmbedder(),
        reranker or FakeReranker(),
        min_score,
        vector_fn=lambda _vec, k, _sup: vector_hits[:k],
        bm25=Bm25Index.build(ROWS),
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

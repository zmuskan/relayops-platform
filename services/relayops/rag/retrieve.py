"""Vector, BM25, hybrid (RRF) and reranked retrieval over policy chunks.

Reads only knowledge tables, so it runs with the `relay_readonly` role.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel
from rank_bm25 import BM25Okapi
from sqlalchemy import Connection, Engine, distinct, select

from relayops.db.tables import knowledge_chunks, knowledge_documents
from relayops.ingestion.embedder import Embedder
from relayops.rag.rerank import Reranker

MAX_QUERY_CHARS = 2000  # longer queries are truncated, not rejected
CANDIDATES = 20  # per retriever, and fused candidates sent to the reranker
RRF_K = 60

Method = Literal["vector", "bm25", "hybrid", "hybrid_rerank"]


class RetrievalError(Exception):
    """Retrieval cannot run safely (for example the query embedder does not match the data)."""


class RetrievedChunk(BaseModel):
    chunk_id: str
    source_id: str
    version: int
    section: str
    content: str
    score: float
    rank: int


class RetrievalResult(BaseModel):
    chunks: list[RetrievedChunk]
    sufficient: bool
    top_score: float
    method: str


@dataclass(frozen=True)
class RetrievedChunkSource:
    """One chunk as loaded for BM25; `superseded` is filtered at search time."""

    chunk_id: str
    source_id: str
    version: int
    section: str
    content: str
    superseded: bool = False


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9₹]+", text.lower())


def _to_chunk(row: RetrievedChunkSource, score: float, rank: int) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=row.chunk_id,
        source_id=row.source_id,
        version=row.version,
        section=row.section,
        content=row.content,
        score=score,
        rank=rank,
    )


def vector_search(
    conn: Connection,
    query_vec: np.ndarray,
    embedder_id: str,
    k: int = CANDIDATES,
    include_superseded: bool = False,
) -> list[RetrievedChunk]:
    """Nearest chunks by cosine distance; refuses data made by a different embedder."""
    distance = knowledge_chunks.c.embedding.cosine_distance(query_vec)
    query = (
        select(
            knowledge_chunks.c.id,
            knowledge_documents.c.source_id,
            knowledge_documents.c.version,
            knowledge_chunks.c.section,
            knowledge_chunks.c.content,
            distance.label("distance"),
        )
        .join(knowledge_documents, knowledge_chunks.c.document_id == knowledge_documents.c.id)
        .where(knowledge_chunks.c.embedder == embedder_id)
        .order_by(distance, knowledge_chunks.c.id)
        .limit(k)
    )
    if not include_superseded:
        query = query.where(knowledge_documents.c.superseded_by_version.is_(None))
    rows = conn.execute(query).all()
    if not rows:
        _check_embedder_matches(conn, embedder_id)
    return [
        RetrievedChunk(
            chunk_id=str(r.id),
            source_id=r.source_id,
            version=r.version,
            section=r.section,
            content=r.content,
            score=1.0 - float(r.distance),
            rank=i,
        )
        for i, r in enumerate(rows, start=1)
    ]


def _check_embedder_matches(conn: Connection, embedder_id: str) -> None:
    stored = sorted(conn.execute(select(distinct(knowledge_chunks.c.embedder))).scalars())
    if stored and embedder_id not in stored:
        raise RetrievalError(f"knowledge was ingested with {stored}, not {embedder_id}")


class Bm25Index:
    """Keyword index over chunk text; one index serves both supersession modes."""

    def __init__(self, rows: Sequence[RetrievedChunkSource], bm25: Any) -> None:
        self._rows = list(rows)
        self._bm25 = bm25

    @classmethod
    def build(cls, rows: Sequence[RetrievedChunkSource]) -> "Bm25Index":
        corpus = [tokenize(r.content) for r in rows]
        return cls(rows, BM25Okapi(corpus) if rows else None)

    def search(
        self, query: str, k: int = CANDIDATES, include_superseded: bool = False
    ) -> list[RetrievedChunk]:
        tokens = tokenize(query)
        if self._bm25 is None or not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        order = sorted(range(len(self._rows)), key=lambda i: (-scores[i], i))
        hits = [i for i in order if include_superseded or not self._rows[i].superseded]
        return [
            _to_chunk(self._rows[i], float(scores[i]), rank)
            for rank, i in enumerate(hits[:k], start=1)
        ]


def load_bm25(conn: Connection) -> Bm25Index:
    """Read every chunk (both supersession states) and index its text."""
    rows = conn.execute(
        select(
            knowledge_chunks.c.id,
            knowledge_documents.c.source_id,
            knowledge_documents.c.version,
            knowledge_chunks.c.section,
            knowledge_chunks.c.content,
            knowledge_documents.c.superseded_by_version,
        )
        .join(knowledge_documents, knowledge_chunks.c.document_id == knowledge_documents.c.id)
        .order_by(knowledge_chunks.c.id)
    ).all()
    return Bm25Index.build(
        [
            RetrievedChunkSource(
                chunk_id=str(r.id),
                source_id=r.source_id,
                version=r.version,
                section=r.section,
                content=r.content,
                superseded=r.superseded_by_version is not None,
            )
            for r in rows
        ]
    )


def rrf_fuse(rankings: Sequence[Sequence[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal rank fusion: score = sum of 1 / (k + rank) over the rankings an id is in."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


VectorFn = Callable[[np.ndarray, int, bool], list[RetrievedChunk]]


class Retriever:
    """Runs one of four retrieval methods. `vector_fn` and `bm25` can be injected for tests."""

    def __init__(
        self,
        readonly_engine: Engine,
        embedder: Embedder,
        reranker: Reranker,
        min_score: float,
        vector_fn: VectorFn | None = None,
        bm25: Bm25Index | None = None,
    ) -> None:
        self._engine = readonly_engine
        self._embedder = embedder
        self._reranker = reranker
        self._min_score = min_score
        self._vector_fn = vector_fn
        self._bm25 = bm25

    def _bm25_index(self) -> Bm25Index:
        if self._bm25 is None:
            with self._engine.connect() as conn:
                self._bm25 = load_bm25(conn)
        return self._bm25

    def _vector(self, query: str, k: int, include_superseded: bool) -> list[RetrievedChunk]:
        query_vec = self._embedder.embed_query(query)
        if self._vector_fn is not None:
            return self._vector_fn(query_vec, k, include_superseded)
        with self._engine.connect() as conn:
            return vector_search(conn, query_vec, self._embedder.id, k, include_superseded)

    def _fuse(self, query: str, include_superseded: bool) -> list[RetrievedChunk]:
        vector_hits = self._vector(query, CANDIDATES, include_superseded)
        bm25_hits = self._bm25_index().search(query, CANDIDATES, include_superseded)
        by_id = {c.chunk_id: c for c in [*bm25_hits, *vector_hits]}
        fused = rrf_fuse([[c.chunk_id for c in vector_hits], [c.chunk_id for c in bm25_hits]])
        return [
            by_id[key].model_copy(update={"score": score, "rank": rank})
            for rank, (key, score) in enumerate(fused[:CANDIDATES], start=1)
        ]

    def _rerank(self, query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
        scores = self._reranker.score(query, [c.content for c in candidates])
        ranked = sorted(zip(candidates, scores, strict=True), key=lambda p: -p[1])
        return [
            c.model_copy(update={"score": s, "rank": rank})
            for rank, (c, s) in enumerate(ranked, start=1)
        ]

    def retrieve(
        self,
        query: str,
        method: Method = "hybrid_rerank",
        top_k: int = 5,
        include_superseded: bool = False,
    ) -> RetrievalResult:
        """Return the best chunks. Queries over MAX_QUERY_CHARS are truncated.

        `sufficient` is only meaningful for hybrid_rerank (top reranker score >= min_score).
        The refusal rule applies to that path only; other methods always report True.
        """
        query = query.strip()[:MAX_QUERY_CHARS].strip()
        if not query:
            raise ValueError("query must not be empty")

        if method == "vector":
            chunks = self._vector(query, top_k, include_superseded)
        elif method == "bm25":
            chunks = self._bm25_index().search(query, top_k, include_superseded)
        elif method == "hybrid":
            chunks = self._fuse(query, include_superseded)[:top_k]
        else:
            chunks = self._rerank(query, self._fuse(query, include_superseded))[:top_k]

        top_score = chunks[0].score if chunks else 0.0
        sufficient = top_score >= self._min_score if method == "hybrid_rerank" else True
        return RetrievalResult(
            chunks=chunks, sufficient=sufficient, top_score=top_score, method=method
        )

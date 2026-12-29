"""Vector, BM25, hybrid (RRF) and reranked retrieval over policy chunks.

Reads only knowledge tables, so it runs with the `relay_readonly` role.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, get_args

import numpy as np
from pydantic import BaseModel
from rank_bm25 import BM25Okapi
from sqlalchemy import Connection, Engine, select

from relayops.db.tables import knowledge_chunks, knowledge_documents
from relayops.ingestion.embedder import Embedder
from relayops.rag.rerank import Reranker

MAX_QUERY_CHARS = 2000  # longer queries are truncated, not rejected
CANDIDATES = 20  # per retriever, and fused candidates sent to the reranker
RRF_K = 60
NOTHING_INGESTED = "no policy is stored: run `python tasks.py ingest-policies`"

Method = Literal["vector", "bm25", "hybrid", "hybrid_rerank"]


class RetrievalError(Exception):
    """Retrieval cannot run safely: nothing is ingested, or another embedder made the vectors."""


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
    top_score: float | None  # None when no chunk was found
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
    stored = sorted(conn.execute(select(knowledge_chunks.c.embedder).distinct()).scalars())
    if not stored:
        raise RetrievalError(NOTHING_INGESTED)
    if embedder_id not in stored:
        raise RetrievalError(f"knowledge was ingested with {stored}, not {embedder_id}")


class Bm25Index:
    """Keyword index over chunk text; one index serves both supersession modes."""

    def __init__(self, rows: Sequence[RetrievedChunkSource]) -> None:
        corpus = [tokenize(r.content) for r in rows]
        self._rows = list(rows)
        self._ids = frozenset(r.chunk_id for r in rows)
        self._words = [frozenset(tokens) for tokens in corpus]
        self._bm25 = BM25Okapi(corpus) if rows else None

    def holds(self, chunk_id: str) -> bool:
        return chunk_id in self._ids

    def search(
        self, query: str, k: int = CANDIDATES, include_superseded: bool = False
    ) -> list[RetrievedChunk]:
        """Best chunks sharing at least one word with the query.

        Overlap is tested on words, not on `score > 0`: BM25Okapi scores a word found in
        exactly half the chunks as 0. Without the test, fusion would reward non-matches.
        """
        tokens = tokenize(query)
        if self._bm25 is None or not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        order = sorted(range(len(self._rows)), key=lambda i: (-scores[i], i))
        hits = [
            i
            for i in order
            if not self._words[i].isdisjoint(tokens)
            and (include_superseded or not self._rows[i].superseded)
        ]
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
    if not rows:
        raise RetrievalError(NOTHING_INGESTED)
    return Bm25Index(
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
    """Reciprocal rank fusion: score = sum of 1 / (k + rank) over the rankings an id is in.

    Ties keep first-seen order. Chunk ids change on every ingestion, so sorting ties by id
    would make the same query rank differently after re-ingesting the same corpus.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: -kv[1])


VectorFn = Callable[[Connection, np.ndarray, str, int, bool], list[RetrievedChunk]]
Bm25Fn = Callable[[Connection], Bm25Index]


class Retriever:
    """Runs one of four retrieval methods. The two search functions can be faked in tests.

    Each query reads the knowledge tables afresh on one connection. The corpus is tiny, and a
    cached keyword index would keep serving a policy after it is superseded.
    """

    def __init__(
        self,
        readonly_engine: Engine,
        embedder: Embedder,
        reranker: Reranker,
        min_score: float,
        vector_fn: VectorFn = vector_search,
        bm25_fn: Bm25Fn = load_bm25,
    ) -> None:
        # Reads need no transaction; autocommit saves the BEGIN and ROLLBACK round trips.
        self._engine = readonly_engine.execution_options(isolation_level="AUTOCOMMIT")
        self._embedder = embedder
        self._reranker = reranker
        self._min_score = min_score
        self._vector_fn = vector_fn
        self._bm25_fn = bm25_fn

    def _vector(self, query: str, k: int, include_superseded: bool) -> list[RetrievedChunk]:
        query_vec = self._embedder.embed_query(query)
        with self._engine.connect() as conn:
            return self._vector_fn(conn, query_vec, self._embedder.id, k, include_superseded)

    def _keyword(self, query: str, k: int, include_superseded: bool) -> list[RetrievedChunk]:
        with self._engine.connect() as conn:
            index = self._bm25_fn(conn)
        return index.search(query, k, include_superseded)

    def _fuse(self, query: str, include_superseded: bool) -> list[RetrievedChunk]:
        query_vec = self._embedder.embed_query(query)
        with self._engine.connect() as conn:
            vector_hits = self._vector_fn(
                conn, query_vec, self._embedder.id, CANDIDATES, include_superseded
            )
            index = self._bm25_fn(conn)
        # Ingestion replaces every chunk id, so an unknown id means it ran between the two reads.
        if not all(index.holds(c.chunk_id) for c in vector_hits):
            raise RetrievalError("policy knowledge changed during the query; try again")
        bm25_hits = index.search(query, CANDIDATES, include_superseded)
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

        No chunks is never sufficient. The refusal rule (top reranker score >= min_score)
        applies to hybrid_rerank only, so nothing but evaluation should use another method.
        """
        query = query.strip()[:MAX_QUERY_CHARS].strip()
        if not query:
            raise ValueError("query must not be empty")
        if method not in get_args(Method):
            raise ValueError(f"unknown retrieval method {method!r}")
        if top_k < 1:
            raise ValueError("top_k must be at least 1")

        if method == "vector":
            chunks = self._vector(query, top_k, include_superseded)
        elif method == "bm25":
            chunks = self._keyword(query, top_k, include_superseded)
        elif method == "hybrid":
            chunks = self._fuse(query, include_superseded)[:top_k]
        else:
            chunks = self._rerank(query, self._fuse(query, include_superseded))[:top_k]

        top_score = chunks[0].score if chunks else None
        sufficient = top_score is not None and (
            method != "hybrid_rerank" or top_score >= self._min_score
        )
        return RetrievalResult(
            chunks=chunks, sufficient=sufficient, top_score=top_score, method=method
        )

# Retrieval comparison (Phase 4)

Code commit: 9a9da805969dc199decb839091ccbad076631948

## Data

Corpus: 11 documents, 56 chunks.

| split | answerable | unanswerable |
|---|---|---|
| dev | 22 | 5 |
| test | 24 | 5 |

## Test retrieval metrics

Answerable test questions only.

| embedder | method | recall@1 | recall@3 | recall@5 | mrr | ndcg@5 |
|---|---|---|---|---|---|---|
| minilm | vector | 0.639 | 0.806 | 0.868 | 0.795 | 0.787 |
| minilm | bm25 | 0.396 | 0.875 | 0.896 | 0.646 | 0.693 |
| minilm | hybrid | 0.694 | 0.792 | 0.854 | 0.842 | 0.806 |
| minilm | hybrid_rerank | 0.736 | 0.938 | 0.938 | 0.910 | 0.882 |
| bge | vector | 0.618 | 0.736 | 0.778 | 0.753 | 0.725 |
| bge | bm25 | 0.396 | 0.875 | 0.896 | 0.646 | 0.693 |
| bge | hybrid | 0.618 | 0.778 | 0.854 | 0.774 | 0.769 |
| bge | hybrid_rerank | 0.736 | 0.938 | 0.938 | 0.910 | 0.882 |

## Choices

Both choices use the dev split only.

| embedder | dev nDCG@5 (hybrid_rerank) |
|---|---|
| minilm | 0.852 |
| bge | 0.852 |

Chosen embedder: minilm (sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41). Rule: highest dev nDCG@5 of hybrid_rerank; unless it beats minilm by less than 0.005, then minilm.

RERANK_MIN_SCORE: -5.1555. Rule: among dev top-reranker scores, refuse the most unanswerable questions while keeping at least 95% of answerable ones.

## Refusal at the chosen threshold

| split | answerable kept | unanswerable refused |
|---|---|---|
| dev | 100.0% | 100.0% |
| test | 100.0% | 100.0% |

## Version traps

Version-trap questions that retrieved a superseded POL-DISPUTE v1 chunk (must be 0).

| embedder | trap questions | vector | bm25 | hybrid | hybrid_rerank |
|---|---|---|---|---|---|
| minilm | 4 | 0 | 0 | 0 | 0 |
| bge | 4 | 0 | 0 | 0 | 0 |

## Latency

Single query, after 3 warm-up queries, including query embedding.

| embedder | method | p50 ms | p95 ms |
|---|---|---|---|
| minilm | vector | 5.7 | 6.5 |
| minilm | bm25 | 2.8 | 2.9 |
| minilm | hybrid | 9.1 | 15.7 |
| minilm | hybrid_rerank | 150.6 | 159.7 |
| bge | vector | 10.4 | 11.6 |
| bge | bm25 | 2.7 | 2.8 |
| bge | hybrid | 13.4 | 14.8 |
| bge | hybrid_rerank | 155.9 | 167.5 |

## Known bias

Known bias: labelled questions written by the corpus author share its vocabulary and framing. Treat the numbers as an upper bound for real user phrasing.

## Models

| model | revision | licence |
|---|---|---|
| sentence-transformers/all-MiniLM-L6-v2 | 1110a243fdf4706b3f48f1d95db1a4f5529b4d41 | Apache-2.0 |
| BAAI/bge-small-en-v1.5 | 5c38ec7c405ec4b44b94cc5a9bb96e735b38267a | MIT |
| cross-encoder/ms-marco-MiniLM-L6-v2 | 233902d25c440f23af6f7d6e94d2946bac0bee0a | Apache-2.0 |

## Generation and Ragas

Generation and Ragas: not run. The evaluation is not built yet (backlog P4-04).

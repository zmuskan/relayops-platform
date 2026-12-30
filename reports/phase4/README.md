# Phase 4 reports

- `retrieval_comparison.md` / `.json`: **historical**, the saved run of 2026-11-23, kept as recorded.
  - It names commit `89eb93b`, but the evaluation code first appears in `9f31fbd`, so it ran from an uncommitted tree. Retrieval, ingestion, corpus and questions did not change between that commit and `59099be`. Later runs mark an uncommitted tree with `-dirty`.
  - Its latency table was measured against Neon, before the change described in `retrieval_round_trips.md`.
- `reproduction-2026-12-30/`: **reproduced**, the same evaluation with the real models at commit `9a9da80`, on local Postgres 18.7 and CPU. The JSON also holds every question's result.
- `retrieval_round_trips.md`: database round trips per query, before and after that change.

## Historical against reproduced

| Measure | Result |
|---|---|
| vector, bm25, hybrid_rerank (the method in use), both embedders and splits | Identical |
| Refusal on both splits, superseded leaks | Identical (100% / 100%, 0 leaks) |
| Chosen embedder and threshold | Identical (MiniLM, -5.1555) |
| hybrid without reranking | Different, see below |

Two runs at `9a9da80` gave identical metrics.

**Why plain hybrid differs.** Reciprocal rank fusion often gives two chunks the same score. The old code ordered those by chunk id, and ids change on every ingestion, so each ingestion could give different numbers. Ties now keep a fixed order. Test split, historical then reproduced:

| embedder | recall@1 | mrr | ndcg@5 |
|---|---|---|---|
| minilm | 0.660, 0.694 | 0.793, 0.842 | 0.784, 0.806 |
| bge | 0.604, 0.618 | 0.747, 0.774 | 0.756, 0.769 |

This is a reproducibility fix, not a better model: on the dev split bge hybrid nDCG@5 went down, from 0.824 to 0.807. Reranking hides the order of ties, so the method in use is unaffected.

**Latency is not comparable.** The reproduced p50 of 151 ms for hybrid_rerank is on a local database; the historical 1,331 ms was against Neon. Latency against Neon has not been re-measured.

Reproduce with `python tasks.py eval-rag --report-dir <folder>`, which leaves the saved results and `rag_config.json` alone.

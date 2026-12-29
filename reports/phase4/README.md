# Phase 4 reports

- `retrieval_comparison.md` / `.json`: the saved run of 2026-11-23, kept as recorded.
  - It names commit `89eb93b`, but the evaluation code first appears in `9f31fbd`, so it ran from an uncommitted tree. Retrieval, ingestion, corpus and questions did not change between that commit and `59099be`. Later runs mark an uncommitted tree with `-dirty`.
  - The BM25 metrics were reproduced on 2026-12-29 on both splits. The vector, hybrid and reranked metrics need the Hugging Face models and have not been reproduced since.
  - The latency table predates the change described in `retrieval_round_trips.md`.
- `retrieval_round_trips.md`: database round trips per query, before and after that change.

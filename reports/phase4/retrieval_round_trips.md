# Network round trips per retrieval

Measured 2026-12-29 with `scripts/profile_retrieval.py`: local Postgres 18.7 behind a proxy that adds 60 ms to every client message, fake embedder and reranker. It isolates database round trips; it is not a Neon or real-model latency measurement.

Before = `59099be` (phase-4). After = the commit that adds this file.

```text
before
added delay per round trip: 60 ms
vector: 4 round trips, 244 ms
bm25: 0 round trips, 0 ms
hybrid: 4 round trips, 245 ms
hybrid_rerank: 4 round trips, 246 ms

after
added delay per round trip: 60 ms
vector: 2 round trips, 123 ms
bm25: 2 round trips, 124 ms
hybrid: 3 round trips, 187 ms
hybrid_rerank: 3 round trips, 187 ms
```

- Before: connection pre-ping, `BEGIN`, `SELECT`, `ROLLBACK`. After: pre-ping and one `SELECT` per source, in autocommit.
- `bm25` was 0 because its index was cached for the life of the process, which kept serving policies after they were superseded. It is now read per query.
- The latency table in `retrieval_comparison.md` (p50 about 1.2 to 1.4 s) was recorded against Neon with the old code and is historical. It has not been re-measured.

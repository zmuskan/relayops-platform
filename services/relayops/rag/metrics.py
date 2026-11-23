"""Retrieval metrics with document + section relevance (design §10).

Labels name `(source_id, section)`, not chunk ids, so changing chunk sizes never
invalidates them. A ranked chunk list is first collapsed to its sections (first
occurrence wins), so two chunks of one section can't fill two of the k slots.
Unanswerable questions have no relevant sections and are scored separately (refusal
rate), never with these functions.
"""

import math
from collections.abc import Sequence

SectionKey = tuple[str, str]  # (source_id, section heading)


def dedupe_sections(ranked: Sequence[SectionKey]) -> list[SectionKey]:
    seen: set[SectionKey] = set()
    result: list[SectionKey] = []
    for key in ranked:
        if key not in seen:
            seen.add(key)
            result.append(key)
    return result


def _check(relevant: set[SectionKey]) -> None:
    if not relevant:
        raise ValueError("no relevant sections: unanswerable questions are scored by refusal")


def recall_at_k(ranked: Sequence[SectionKey], relevant: set[SectionKey], k: int) -> float:
    _check(relevant)
    top = set(dedupe_sections(ranked)[:k])
    return len(top & relevant) / len(relevant)


def mrr(ranked: Sequence[SectionKey], relevant: set[SectionKey]) -> float:
    _check(relevant)
    for rank, key in enumerate(dedupe_sections(ranked), start=1):
        if key in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked: Sequence[SectionKey], relevant: set[SectionKey], k: int) -> float:
    """Binary-relevance nDCG@k."""
    _check(relevant)
    top = dedupe_sections(ranked)[:k]
    dcg = sum(1.0 / math.log2(rank + 1) for rank, key in enumerate(top, 1) if key in relevant)
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, min(len(relevant), k) + 1))
    return dcg / ideal

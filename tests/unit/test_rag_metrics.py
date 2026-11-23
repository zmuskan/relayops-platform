import math

import pytest

from relayops.rag.metrics import dedupe_sections, mrr, ndcg_at_k, recall_at_k

A = ("POL-A", "One")
B = ("POL-A", "Two")
C = ("POL-B", "One")
D = ("POL-C", "One")


def test_dedupe_keeps_first_occurrence_order() -> None:
    assert dedupe_sections([A, B, A, C, B]) == [A, B, C]


def test_recall_at_k() -> None:
    ranked = [A, C, B, D]

    assert recall_at_k(ranked, {B, D}, k=1) == 0.0
    assert recall_at_k(ranked, {B, D}, k=3) == 0.5
    assert recall_at_k(ranked, {B, D}, k=4) == 1.0


def test_recall_counts_duplicate_chunks_of_one_section_once() -> None:
    # Two chunks of the same section must not take two of the k slots.
    assert recall_at_k([A, A, B], {B}, k=2) == 1.0


def test_mrr_is_reciprocal_rank_of_first_hit() -> None:
    assert mrr([C, A, B], {B}) == pytest.approx(1 / 3)
    assert mrr([C, D], {B}) == 0.0


def test_ndcg_hand_computed() -> None:
    # relevant at ranks 2 and 3: DCG = 1/log2(3) + 1/log2(4); ideal = 1 + 1/log2(3)
    expected = (1 / math.log2(3) + 1 / math.log2(4)) / (1 + 1 / math.log2(3))

    assert ndcg_at_k([C, A, B], {A, B}, k=3) == pytest.approx(expected)


def test_ndcg_perfect_and_empty() -> None:
    assert ndcg_at_k([A, B], {A, B}, k=5) == pytest.approx(1.0)
    assert ndcg_at_k([C, D], {A}, k=5) == 0.0


def test_metrics_reject_empty_relevant_set() -> None:
    with pytest.raises(ValueError, match="unanswerable"):
        recall_at_k([A], set(), k=1)

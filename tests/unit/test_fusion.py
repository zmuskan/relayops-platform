import pytest

from relayops.rag.retrieve import rrf_fuse


def test_rrf_matches_hand_computed_scores() -> None:
    fused = dict(rrf_fuse([["a", "b", "c"], ["b", "a"]], k=60))

    assert fused["a"] == pytest.approx(1 / 61 + 1 / 62)
    assert fused["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert fused["c"] == pytest.approx(1 / 63)


def test_rrf_handles_disjoint_rankings() -> None:
    fused = rrf_fuse([["a", "b"], ["c", "d"]])

    assert [key for key, _ in fused] == ["a", "c", "b", "d"]
    assert fused[0][1] == pytest.approx(1 / 61)


def test_rrf_ties_do_not_depend_on_chunk_ids() -> None:
    # Ingestion gives every chunk a new id, so ids must never decide the order.
    before = [key for key, _ in rrf_fuse([["9", "x"], ["8", "y"]])]
    after = [key for key, _ in rrf_fuse([["109", "x"], ["110", "y"]])]

    assert before == ["9", "8", "x", "y"]
    assert after == ["109", "110", "x", "y"]

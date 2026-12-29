import inspect

import pytest

from relayops.rag import evaluate
from relayops.rag.evaluate import (
    choose_embedder,
    choose_threshold_dev,
    percentile,
    question_split,
    refusal_rates,
)


def test_question_split_is_stable_and_uses_both_parts() -> None:
    texts = [f"question number {i}" for i in range(40)]

    parts = [question_split(t) for t in texts]

    assert parts == [question_split(t) for t in texts]
    assert set(parts) == {"dev", "test"}


def test_threshold_maximises_refusal_while_keeping_95_percent() -> None:
    answerable = [float(i) for i in range(1, 21)]
    unanswerable = [0.5, 1.5, 2.5, 10.0]

    choice = choose_threshold_dev(answerable, unanswerable)

    assert choice.threshold == 2.0
    assert choice.kept_answerable == pytest.approx(19 / 20)
    assert choice.refused_unanswerable == pytest.approx(2 / 4)
    assert choice.note is None


def test_threshold_without_separation_falls_back_to_min_answerable() -> None:
    answerable = [float(i) for i in range(1, 21)]

    choice = choose_threshold_dev(answerable, [30.0, 40.0])

    assert choice.threshold == 1.0
    assert choice.refused_unanswerable == 0.0
    assert choice.note is not None and "no separating threshold" in choice.note


def test_refusal_rates_apply_threshold_to_scores() -> None:
    kept, refused = refusal_rates([1.0, 2.0, 3.0, 4.0], [0.0, 2.5], threshold=2.0)

    assert kept == 0.75
    assert refused == 0.5


def test_choose_embedder_picks_higher_dev_ndcg() -> None:
    assert choose_embedder({"minilm": 0.70, "bge": 0.80}) == "bge"


def test_choose_embedder_tie_prefers_minilm() -> None:
    assert choose_embedder({"minilm": 0.700, "bge": 0.703}) == "minilm"


def test_percentile_interpolates() -> None:
    assert percentile([10.0, 20.0, 30.0, 40.0, 50.0], 50) == 30.0
    assert percentile([10.0, 20.0], 95) == pytest.approx(19.5)


def test_choice_functions_take_dev_data_only() -> None:
    assert list(inspect.signature(choose_embedder).parameters) == ["dev_ndcg5"]
    assert list(inspect.signature(choose_threshold_dev).parameters) == [
        "dev_answerable_scores",
        "dev_unanswerable_scores",
    ]
    assert hasattr(evaluate, "question_split")

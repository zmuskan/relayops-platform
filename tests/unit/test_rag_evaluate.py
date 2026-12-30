from dataclasses import replace
from typing import Any

import pytest

from relayops.rag.evaluate import (
    METHOD_NAMES,
    EmbedderRun,
    Question,
    Record,
    build_results,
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


def _run(questions: list[Question], test_split_is_good: bool) -> EmbedderRun:
    """Perfect dev records; test records are perfect or useless."""
    records = []
    for q in questions:
        good = question_split(q.question) == "dev" or test_split_is_good
        score = (5.0 if q.answerable else -5.0) if good else 0.0
        records.append(Record(q, sorted(q.relevant) if good else [("X", "x")], score, False))
    return EmbedderRun(
        {m: [replace(r) for r in records] for m in METHOD_NAMES}, {m: [1.0] for m in METHOD_NAMES}
    )


def _results(test_split_is_good: bool) -> dict[str, Any]:
    questions = [
        Question(f"Q{i}", f"question {i}", frozenset({("S", "s")} if i % 2 else ()), i % 2 == 1, ())
        for i in range(40)
    ]
    run = _run(questions, test_split_is_good)
    model_id = "sentence-transformers/all-MiniLM-L6-v2@r"
    counts = {"documents": 1, "chunks": 1}
    return build_results({"minilm": run}, {"minilm": model_id}, counts, questions, "c")


def test_choices_do_not_move_when_test_results_change() -> None:
    good, bad = _results(True), _results(False)

    assert good["metrics"]["test"] != bad["metrics"]["test"]
    assert good["choices"] == bad["choices"]


def test_results_keep_per_question_rankings() -> None:
    rows = _results(True)["per_question"]["minilm"]["hybrid_rerank"]

    assert len(rows) == 40
    assert rows[1] == {"id": "Q1", "ranked": [["S", "s"]], "top_score": 5.0}

"""Hand-computed toy checks for relayops.ml.metrics."""

import numpy as np
import pytest

from relayops.ml.metrics import (
    classification_metrics,
    coverage,
    expected_calibration_error,
    latency_percentiles,
    ood_auroc,
    top_confusions,
    workflow_accuracy,
)

Y_TRUE = np.array([0, 0, 1, 1, 2, 2])
Y_PRED = np.array([0, 1, 1, 1, 2, 0])


def test_classification_metrics_accuracy_and_recall() -> None:
    result = classification_metrics(Y_TRUE, Y_PRED, 3)
    assert result["accuracy"] == pytest.approx(4 / 6)
    assert result["per_class_recall"] == pytest.approx([0.5, 1.0, 0.5])


def test_classification_metrics_f1_values() -> None:
    # per-class F1 = 0.5, 0.8, 2/3 with equal support
    expected = (0.5 + 0.8 + 2 / 3) / 3
    result = classification_metrics(Y_TRUE, Y_PRED, 3)
    assert result["macro_f1"] == pytest.approx(expected)
    assert result["weighted_f1"] == pytest.approx(expected)


def test_classification_metrics_zero_recall_for_absent_class() -> None:
    result = classification_metrics(np.array([0, 0]), np.array([0, 0]), 3)
    assert result["per_class_recall"] == pytest.approx([1.0, 0.0, 0.0])


def test_top_confusions_sorted_by_count_then_name() -> None:
    y_true = np.array([0, 0, 0, 1, 1, 2])
    y_pred = np.array([1, 1, 0, 0, 1, 0])
    result = top_confusions(y_true, y_pred, ["a", "b", "c"], k=10)
    assert result == [("a", "b", 2), ("b", "a", 1), ("c", "a", 1)]


def test_top_confusions_respects_k() -> None:
    y_true = np.array([0, 0, 1])
    y_pred = np.array([1, 1, 0])
    assert top_confusions(y_true, y_pred, ["a", "b"], k=1) == [("a", "b", 2)]


def test_workflow_accuracy_counts_same_workflow_as_correct() -> None:
    mapping = {"a": "w1", "b": "w1", "c": "w2"}
    y_true = np.array([0, 1, 2, 2])
    y_pred = np.array([1, 0, 2, 0])
    assert workflow_accuracy(y_true, y_pred, ["a", "b", "c"], mapping) == 0.75


def test_ece_is_zero_when_confidence_matches_accuracy() -> None:
    probs = np.array([[0.8, 0.2]] * 5)
    y_true = np.array([0, 0, 0, 0, 1])
    assert expected_calibration_error(probs, y_true) == pytest.approx(0.0)


def test_ece_overconfident_model() -> None:
    probs = np.array([[1.0, 0.0], [1.0, 0.0]])
    y_true = np.array([0, 1])
    assert expected_calibration_error(probs, y_true) == pytest.approx(0.5)


def test_ood_auroc_separable_is_one() -> None:
    assert ood_auroc(np.array([0.9, 0.8]), np.array([0.2, 0.1])) == 1.0


def test_ood_auroc_reversed_is_zero() -> None:
    assert ood_auroc(np.array([0.1, 0.2]), np.array([0.8, 0.9])) == 0.0


def test_coverage_counts_at_or_above_threshold() -> None:
    assert coverage(np.array([0.1, 0.5, 0.9, 0.9]), 0.9) == 0.5


def test_latency_percentiles() -> None:
    result = latency_percentiles([1.0, 2.0, 3.0, 4.0, 5.0])
    assert result == pytest.approx({"p50": 3.0, "p95": 4.8})

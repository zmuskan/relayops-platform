"""Pure evaluation metrics for the intent classifier.

Numpy arrays / sequences in, plain Python data out, so results serialise
straight to JSON reports.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import numpy.typing as npt
from sklearn.metrics import f1_score, recall_score, roc_auc_score

IntArray = npt.NDArray[np.integer[Any]]
FloatArray = npt.NDArray[np.floating[Any]]


def classification_metrics(y_true: IntArray, y_pred: IntArray, n_labels: int) -> dict[str, Any]:
    """Accuracy, macro/weighted F1 and per-class recall over all labels."""
    labels = list(range(n_labels))
    recalls = recall_score(y_true, y_pred, labels=labels, average=None, zero_division=0)
    return {
        "accuracy": float(np.mean(y_true == y_pred)),
        "macro_f1": float(
            f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0)
        ),
        "weighted_f1": float(
            f1_score(y_true, y_pred, labels=labels, average="weighted", zero_division=0)
        ),
        "per_class_recall": [float(r) for r in recalls],
    }


def top_confusions(
    y_true: IntArray, y_pred: IntArray, labels: Sequence[str], k: int = 10
) -> list[tuple[str, str, int]]:
    """Most frequent (true, predicted, count) mistakes; ties sorted by name."""
    pairs = zip(y_true.tolist(), y_pred.tolist(), strict=True)
    counts: Counter[tuple[str, str]] = Counter(
        (labels[t], labels[p]) for t, p in pairs if t != p
    )
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [(true, pred, n) for (true, pred), n in ranked[:k]]


def workflow_accuracy(
    y_true: IntArray, y_pred: IntArray, labels: Sequence[str], mapping: Mapping[str, str]
) -> float:
    """Share of predictions landing in the right workflow, even if intent differs."""
    pairs = zip(y_true.tolist(), y_pred.tolist(), strict=True)
    hits = sum(mapping[labels[t]] == mapping[labels[p]] for t, p in pairs)
    return hits / len(y_true)


def expected_calibration_error(probs: FloatArray, y_true: IntArray, bins: int = 15) -> float:
    """ECE: |accuracy - confidence| per equal-width bin, weighted by bin size."""
    confidence = probs.max(axis=1)
    correct = (probs.argmax(axis=1) == y_true).astype(float)
    # confidence == 1.0 must land in the last bin, not one past it
    bin_ids = np.minimum((confidence * bins).astype(int), bins - 1)
    ece = 0.0
    for b in range(bins):
        mask = bin_ids == b
        if mask.any():
            gap = abs(correct[mask].mean() - confidence[mask].mean())
            ece += mask.mean() * gap
    return float(ece)


def ood_auroc(in_conf: FloatArray, ood_conf: FloatArray) -> float:
    """AUROC of confidence as an in-domain detector (in-domain = positive)."""
    scores = np.concatenate([in_conf, ood_conf])
    labels = np.concatenate([np.ones(len(in_conf)), np.zeros(len(ood_conf))])
    return float(roc_auc_score(labels, scores))


def coverage(conf: FloatArray, threshold: float) -> float:
    """Fraction of items whose confidence is at or above the threshold."""
    return float(np.mean(conf >= threshold))


def latency_percentiles(seconds: Sequence[float]) -> dict[str, float]:
    """p50 and p95 latency in the same unit as the input."""
    p50, p95 = np.percentile(np.asarray(seconds, dtype=float), [50, 95])
    return {"p50": float(p50), "p95": float(p95)}

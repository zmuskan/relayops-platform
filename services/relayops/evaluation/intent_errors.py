"""Where the intent classifier is wrong, and whether its confidence says so. Pure.

What counts for the agent is not the label but the workflow, and not every mistake but the
confident ones: an uncertain guess never reaches the rules (decision 0010).
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy.stats import spearmanr
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

from relayops.data.intent_workflows import INTENT_WORKFLOWS, WORKFLOWS

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]

RELIABILITY_BINS = 10


@dataclass(frozen=True)
class Predictions:
    """Calibrated probabilities for labelled texts. `labels` are the names of the columns."""

    labels: Sequence[str]
    probs: FloatArray
    truth: IntArray

    @property
    def guess(self) -> IntArray:
        return np.asarray(self.probs.argmax(axis=1), dtype=np.int64)

    @property
    def confidence(self) -> FloatArray:
        return np.asarray(self.probs.max(axis=1), dtype=np.float64)

    def workflows(self, which: IntArray) -> list[str]:
        return [INTENT_WORKFLOWS[self.labels[i]] for i in which]

    @property
    def wrong_workflow(self) -> npt.NDArray[np.bool_]:
        pairs = zip(self.workflows(self.truth), self.workflows(self.guess), strict=True)
        return np.array([true != guess for true, guess in pairs], dtype=bool)


def per_class(p: Predictions, threshold: float) -> list[dict[str, Any]]:
    """Weakest class first."""
    columns = list(range(len(p.labels)))
    scores = precision_recall_fscore_support(p.truth, p.guess, labels=columns, zero_division=0)
    rows = []
    for i, label in enumerate(p.labels):
        mine = p.truth == i
        mistaken = Counter(p.labels[g] for g in p.guess[mine] if g != i).most_common(1)
        rows.append(
            {
                "intent": label,
                "workflow": INTENT_WORKFLOWS[label],
                "precision": float(scores[0][i]),
                "recall": float(scores[1][i]),
                "f1": float(scores[2][i]),
                "support": int(scores[3][i]),
                "uncertain": float(np.mean(p.confidence[mine] < threshold)),
                "most_often_taken_for": mistaken[0][0] if mistaken else None,
            }
        )
    return sorted(rows, key=lambda r: (r["f1"], r["intent"]))


def intent_confusion(p: Predictions) -> list[list[int]]:
    matrix = confusion_matrix(p.truth, p.guess, labels=list(range(len(p.labels))))
    return [[int(n) for n in row] for row in matrix]


def workflow_confusion(p: Predictions, certain_above: float | None = None) -> dict[str, Any]:
    """Rows: the right workflow. With a threshold, only what the agent would act on."""
    keep = np.ones(len(p.truth), dtype=bool)
    if certain_above is not None:
        keep = p.confidence >= certain_above
    matrix = confusion_matrix(
        p.workflows(p.truth[keep]), p.workflows(p.guess[keep]), labels=list(WORKFLOWS)
    )
    return {"workflows": list(WORKFLOWS), "counts": [[int(n) for n in row] for row in matrix]}


def reliability(p: Predictions) -> list[dict[str, float]]:
    """Mean confidence against accuracy, by confidence. Equal numbers mean well calibrated."""
    bins = np.minimum((p.confidence * RELIABILITY_BINS).astype(int), RELIABILITY_BINS - 1)
    right = p.guess == p.truth
    return [
        {
            "from": b / RELIABILITY_BINS,
            "count": int(mask.sum()),
            "confidence": float(p.confidence[mask].mean()),
            "accuracy": float(right[mask].mean()),
        }
        for b in range(RELIABILITY_BINS)
        if (mask := bins == b).any()
    ]


def routing(p: Predictions, threshold: float) -> dict[str, float]:
    """What the threshold does: how much it holds back, and how many mistakes it lets through."""
    certain, wrong = p.confidence >= threshold, p.wrong_workflow
    return {
        "texts": len(p.truth),
        "accuracy": float(np.mean(p.guess == p.truth)),
        "right_workflow": float(np.mean(~wrong)),
        "uncertain": float(np.mean(~certain)),
        "wrong_workflow": int(wrong.sum()),
        "wrong_workflow_held_back": int((wrong & ~certain).sum()),
        "wrong_workflow_certain": int((wrong & certain).sum()),
        "wrong_among_certain": float(np.mean(wrong[certain])) if certain.any() else 0.0,
    }


def certain_mistakes(p: Predictions, threshold: float) -> list[dict[str, Any]]:
    """Confident wrong workflows, by pair of intents, most frequent first."""
    pairs = Counter(
        (p.labels[t], p.labels[g])
        for t, g, c, wrong in zip(p.truth, p.guess, p.confidence, p.wrong_workflow, strict=True)
        if wrong and c >= threshold
    )
    return [
        {
            "intent": true,
            "taken_for": guess,
            "workflow": INTENT_WORKFLOWS[true],
            "wrong_workflow": INTENT_WORKFLOWS[guess],
            "count": n,
        }
        for (true, guess), n in sorted(pairs.items(), key=lambda item: (-item[1], item[0]))
    ]


def threshold_sweep(
    val: Predictions,
    test: Predictions,
    bank: Predictions,
    ood: FloatArray,
    coverages: Sequence[float],
) -> list[dict[str, float]]:
    """Thresholds fixed on validation data, their effect read on other data."""
    rows = []
    for wanted in coverages:
        threshold = float(np.quantile(val.confidence, 1 - wanted))
        effect, on_bank = routing(test, threshold), routing(bank, threshold)
        rows.append(
            {
                "val_coverage": wanted,
                "threshold": threshold,
                "test_uncertain": effect["uncertain"],
                "test_wrong_workflow_certain": effect["wrong_workflow_certain"],
                "test_wrong_among_certain": effect["wrong_among_certain"],
                "bank_uncertain": on_bank["uncertain"],
                "bank_wrong_workflow_certain": on_bank["wrong_workflow_certain"],
                "off_topic_rejected": float(np.mean(ood < threshold)),
            }
        )
    return rows


def size_against_recall(train: IntArray, p: Predictions) -> dict[str, float]:
    """Do the classes with few training texts do worse? If not, balancing has nothing to fix."""
    counts = np.bincount(train, minlength=len(p.labels))
    recall = [float(np.mean(p.guess[p.truth == i] == i)) for i in range(len(p.labels))]
    result = spearmanr(counts, recall)
    return {
        "smallest_class": int(counts.min()),
        "largest_class": int(counts.max()),
        "spearman": float(result.statistic),
        "p_value": float(result.pvalue),
    }

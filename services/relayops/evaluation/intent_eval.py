"""Error analysis of the trained intent classifier. Run: python tasks.py eval-intent

Trains nothing that is served. Two small experiments with a fast model ask whether more data
or class balancing would be worth a real training run.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from relayops.core.config import MLSettings, load_ml_settings
from relayops.core.git import current_commit
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.evaluation import intent_errors, intent_report
from relayops.evaluation.intent_errors import FloatArray, IntArray, Predictions
from relayops.ml.calibration import softmax
from relayops.ml.datasets import Split
from relayops.ml.experiment import MINILM, MINILM_REVISION, ExperimentData, load_data
from relayops.ml.inference import IntentClassifier, load_intent_classifier
from relayops.ml.metrics import classification_metrics, expected_calibration_error
from relayops.ml.models import EmbeddingLogReg

ROOT = Path(__file__).resolve().parents[3]
REPORT_DIR = ROOT / "reports" / "phase8"
BANK_TICKETS = ROOT / "data" / "eval" / "bank_tickets.json"
COVERAGES = (0.99, 0.97, 0.95, 0.9, 0.85, 0.8)
PILOT_SEED = 1
REPEATED = 10  # so that a few tickets weigh as much as a class of BANKING77


@dataclass(frozen=True)
class BankTickets:
    """Hand-written Indian bank tickets. `vague` names no request, so only uncertain is right."""

    texts: list[str]
    intents: list[str]
    vague: list[str]

    def half(self, part: int) -> tuple[list[str], list[str]]:
        """Every second ticket of each intent, in file order: fixed, and even over intents."""
        seen: dict[str, int] = {}
        texts, intents = [], []
        for text, intent in zip(self.texts, self.intents, strict=True):
            n = seen[intent] = seen.get(intent, -1) + 1
            if n % 2 == part:
                texts.append(text)
                intents.append(intent)
        return texts, intents


def load_bank_tickets(path: Path = BANK_TICKETS) -> BankTickets:
    rows = json.loads(path.read_text(encoding="utf-8"))
    unknown = {r["intent"] for r in rows if r["intent"] is not None} - INTENT_WORKFLOWS.keys()
    if unknown:
        raise ValueError(f"unknown intents in {path.name}: {sorted(unknown)}")
    requests = [r for r in rows if r["intent"] is not None]
    return BankTickets(
        [r["text"] for r in requests],
        [r["intent"] for r in requests],
        [r["text"] for r in rows if r["intent"] is None],
    )


def _ids(labels: Sequence[str], names: Sequence[str]) -> IntArray:
    return np.array([labels.index(name) for name in names], dtype=np.int64)


def _confidence(probs: FloatArray) -> FloatArray:
    return np.asarray(probs.max(axis=1), dtype=np.float64)


def bank_section(
    found: Predictions, vague: FloatArray, tickets: BankTickets, threshold: float
) -> dict[str, Any]:
    return {
        "routing": intent_errors.routing(found, threshold),
        "by_intent": {
            intent: {
                "texts": int(mine.sum()),
                "right_workflow": int((mine & ~found.wrong_workflow).sum()),
                "uncertain": int((mine & (found.confidence < threshold)).sum()),
            }
            for intent in dict.fromkeys(tickets.intents)
            if (mine := np.array([i == intent for i in tickets.intents])).any()
        },
        "certain_mistakes": intent_errors.certain_mistakes(found, threshold),
        "vague_texts": len(tickets.vague),
        "vague_marked_uncertain": int((vague < threshold).sum()),
    }


def pilot(data: ExperimentData, tickets: BankTickets) -> list[dict[str, Any]]:
    """Frozen embeddings with logistic regression: seconds to train instead of an hour."""
    extra_texts, extra_intents = tickets.half(0)
    held_texts, held_intents = tickets.half(1)
    extra = Split(tuple(extra_texts), tuple(int(i) for i in _ids(data.labels, extra_intents)))

    def with_extra(times: int) -> Split:
        return Split(data.fit.texts + extra.texts * times, data.fit.labels + extra.labels * times)

    encoder = EmbeddingLogReg(MINILM, MINILM_REVISION, PILOT_SEED, "cpu", len(data.labels))

    def measure(name: str, fit: Split, class_weight: str | None) -> dict[str, Any]:
        encoder.classifier.set_params(class_weight=class_weight)
        encoder.fit(fit.texts, fit.labels)

        def found(texts: Sequence[str], truth: IntArray) -> Predictions:
            return Predictions(data.labels, softmax(encoder.logits(texts)), truth)

        def macro_f1(split: Split) -> float:
            p = found(split.texts, np.array(split.labels, dtype=np.int64))
            return float(classification_metrics(p.truth, p.guess, len(data.labels))["macro_f1"])

        bank = found(held_texts, _ids(data.labels, held_intents))
        return {
            "name": name,
            "training_texts": len(fit.texts),
            "val_macro_f1": macro_f1(data.val),
            "test_macro_f1": macro_f1(data.test),
            "bank_tickets": len(held_texts),
            "bank_right_workflow": int((~bank.wrong_workflow).sum()),
        }

    return [
        measure("as trained today", data.fit, None),
        measure("balanced classes", data.fit, "balanced"),
        measure(f"with {len(extra_texts)} bank tickets added", with_extra(1), None),
        measure(f"the same {len(extra_texts)}, each {REPEATED} times", with_extra(REPEATED), None),
    ]


def analyse(classifier: IntentClassifier, data: ExperimentData) -> dict[str, Any]:
    meta = classifier.metadata
    if meta.threshold is None:
        raise ValueError("this model has no confidence threshold, so nothing is ever uncertain")

    def predict(split: Split) -> Predictions:
        probs = softmax(classifier.model.logits(split.texts), meta.temperature)
        return Predictions(meta.labels, probs, np.array(split.labels, dtype=np.int64))

    val, test = predict(data.val), predict(data.test)
    off_topic = _confidence(softmax(classifier.model.logits(data.ood_heldout), meta.temperature))
    overall = classification_metrics(test.truth, test.guess, len(meta.labels))
    tickets = load_bank_tickets()
    bank = Predictions(
        meta.labels,
        softmax(classifier.model.logits(tickets.texts), meta.temperature),
        _ids(meta.labels, tickets.intents),
    )
    vague = _confidence(softmax(classifier.model.logits(tickets.vague), meta.temperature))
    return {
        "test": {
            "accuracy": overall["accuracy"],
            "macro_f1": overall["macro_f1"],
            "weighted_f1": overall["weighted_f1"],
            "calibration_error": expected_calibration_error(test.probs, test.truth),
            "routing": intent_errors.routing(test, meta.threshold),
            "off_topic_rejected": float(np.mean(off_topic < meta.threshold)),
        },
        "per_class": intent_errors.per_class(test, meta.threshold),
        "reliability": intent_errors.reliability(test),
        "workflow_confusion": intent_errors.workflow_confusion(test),
        "workflow_confusion_certain": intent_errors.workflow_confusion(test, meta.threshold),
        "certain_mistakes": intent_errors.certain_mistakes(test, meta.threshold),
        "threshold_sweep": intent_errors.threshold_sweep(val, test, bank, off_topic, COVERAGES),
        "class_size": intent_errors.size_against_recall(
            np.array(data.fit.labels, dtype=np.int64), test
        ),
        "bank_tickets": bank_section(bank, vague, tickets, meta.threshold),
        "pilot": pilot(data, tickets),
        "labels": list(meta.labels),
        "confusion": intent_errors.intent_confusion(test),
    }


def _about(classifier: IntentClassifier, settings: MLSettings) -> dict[str, Any]:
    meta = classifier.metadata
    return {
        "git_commit": current_commit(ROOT),
        "created_at": datetime.now(UTC).isoformat(),
        "classifier": {
            "kind": meta.model_kind,
            "mlflow_run_id": meta.mlflow_run_id,
            "trained_at": meta.created_at,
            "git_commit": meta.git_commit,
            "temperature": meta.temperature,
            "threshold": meta.threshold,
            "revisions": meta.revisions,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m relayops.evaluation.intent_eval")
    parser.add_argument("--report-dir", type=Path, default=REPORT_DIR)
    args = parser.parse_args(argv)
    settings = load_ml_settings()
    classifier = load_intent_classifier(settings)
    if classifier is None:
        print("error: no trained classifier: run `tasks.py train-intent` first", file=sys.stderr)
        return 1
    about = _about(classifier, settings)
    report = {"run": about, **analyse(classifier, load_data(settings.data_dir, quick=False))}
    intent_report.write(report, args.report_dir)
    print(intent_report.headline(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

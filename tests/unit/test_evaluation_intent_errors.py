"""The classifier's error analysis, on a handful of made-up predictions."""

import numpy as np

from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.evaluation import intent_errors
from relayops.evaluation.intent_errors import Predictions
from relayops.evaluation.intent_eval import load_bank_tickets

LABELS = ["failed_transfer", "declined_transfer", "transaction_charged_twice"]
# Right; wrong label but same workflow; wrong workflow and sure; wrong workflow and unsure.
FOUND = Predictions(
    LABELS,
    np.array([[0.9, 0.05, 0.05], [0.9, 0.1, 0.0], [0.8, 0.0, 0.2], [0.3, 0.3, 0.4]]),
    np.array([0, 1, 2, 0]),
)


def test_what_counts_is_the_workflow_and_the_confidence() -> None:
    found = intent_errors.routing(FOUND, 0.7)

    assert (found["accuracy"], found["right_workflow"]) == (0.25, 0.5)
    assert (found["wrong_workflow_held_back"], found["wrong_workflow_certain"]) == (1, 1)
    assert found["wrong_among_certain"] == 1 / 3


def test_confident_mistakes_are_listed_by_pair() -> None:
    [mistake] = intent_errors.certain_mistakes(FOUND, 0.7)

    assert (mistake["intent"], mistake["taken_for"], mistake["count"]) == (
        "transaction_charged_twice",
        "failed_transfer",
        1,
    )


def test_confusion_counts_every_text_once() -> None:
    assert np.sum(intent_errors.intent_confusion(FOUND)) == 4
    assert np.sum(intent_errors.workflow_confusion(FOUND)["counts"]) == 4
    assert np.sum(intent_errors.workflow_confusion(FOUND, 0.7)["counts"]) == 3


def test_reliability_covers_every_text() -> None:
    assert sum(b["count"] for b in intent_errors.reliability(FOUND)) == 4


def test_weakest_class_comes_first() -> None:
    rows = intent_errors.per_class(FOUND, 0.7)

    assert [r["f1"] for r in rows] == sorted(r["f1"] for r in rows)
    assert {r["intent"] for r in rows} == set(LABELS)


def test_bank_tickets_are_labelled_with_known_intents_and_split_without_overlap() -> None:
    tickets = load_bank_tickets()
    (first, _), (second, _) = tickets.half(0), tickets.half(1)

    assert set(tickets.intents) <= INTENT_WORKFLOWS.keys()
    assert not set(first) & set(second)
    assert sorted(first + second) == sorted(tickets.texts)
    assert tickets.vague

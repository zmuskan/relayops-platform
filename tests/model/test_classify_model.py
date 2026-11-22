"""Needs a trained, selected intent model: python tasks.py test --model."""

import statistics
import sys
import time

import pytest

from relayops.core.config import load_ml_settings
from relayops.ml.inference import IntentClassifier, load_intent_classifier

pytestmark = pytest.mark.model

SHORT_TEXTS = [
    "My transfer failed and the money left my account",
    "How do I activate my new card?",
    "Why was my card payment declined?",
    "I was charged twice for the same purchase",
    "Where is my refund?",
    "What is the exchange rate for euros?",
    "I lost my card, please block it",
    "My top up has not arrived yet",
]


@pytest.fixture(scope="module")
def classifier() -> IntentClassifier:
    loaded = load_intent_classifier(load_ml_settings())
    if loaded is None:
        pytest.skip("no selected intent model")
    return loaded


def test_real_model_classifies_example_ticket_as_failed_transfer_workflow(
    classifier: IntentClassifier,
) -> None:
    prediction = classifier.predict("My transfer failed but the money left my account")

    assert prediction.workflow == "failed_transfer"


def test_real_model_flags_gibberish_uncertain(classifier: IntentClassifier) -> None:
    if not classifier.has_threshold:
        pytest.skip("selected model has no OOD threshold")

    assert classifier.predict("asdkjh qwe zzz").uncertain


def test_real_model_p95_latency_under_100ms_cpu(classifier: IntentClassifier) -> None:
    torch = sys.modules.get("torch")
    if torch is not None:
        torch.set_num_threads(4)
    for i in range(10):
        classifier.predict(SHORT_TEXTS[i % len(SHORT_TEXTS)])
    timings_ms = []
    for i in range(200):
        start = time.perf_counter()
        classifier.predict(SHORT_TEXTS[i % len(SHORT_TEXTS)])
        timings_ms.append((time.perf_counter() - start) * 1000)

    p95 = statistics.quantiles(timings_ms, n=20)[-1]
    assert p95 < 100, f"p95 {p95:.1f} ms"

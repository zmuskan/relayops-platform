import inspect

import numpy as np
import pytest

from relayops.ml.calibration import (
    T_MAX,
    T_MIN,
    FloatArray,
    IntArray,
    choose_threshold,
    fit_temperature,
    nll,
    select_model,
    softmax,
    temperature_on_bound,
)


def synthetic_logits(
    scale: float, n: int = 4000, k: int = 5, seed: int = 0
) -> tuple[FloatArray, IntArray]:
    """Logits whose correctly-calibrated temperature is `scale`."""
    rng = np.random.default_rng(seed)
    true_logits = rng.normal(0, 2, size=(n, k))
    probs = softmax(true_logits)
    labels = np.array([rng.choice(k, p=p) for p in probs])
    return true_logits * scale, labels


def test_softmax_rows_sum_to_one() -> None:
    probs = softmax(np.array([[1.0, 2.0, 3.0], [0.0, 0.0, 0.0]]), temperature=2.0)

    assert np.allclose(probs.sum(axis=1), 1.0)


def test_fit_temperature_recovers_known_temperature() -> None:
    logits, labels = synthetic_logits(scale=3.0)

    assert fit_temperature(logits, labels) == pytest.approx(3.0, abs=0.15)


def test_fit_temperature_keeps_one_when_not_better() -> None:
    logits, labels = synthetic_logits(scale=1.0)

    temperature = fit_temperature(logits, labels)

    assert nll(logits, labels, temperature) <= nll(logits, labels, 1.0)
    assert temperature == pytest.approx(1.0, abs=0.1)


def test_temperature_on_bound_is_flagged() -> None:
    assert temperature_on_bound(T_MIN)
    assert temperature_on_bound(T_MAX)
    assert not temperature_on_bound(1.7)


def test_choose_threshold_meets_coverage() -> None:
    val_conf = np.linspace(0.01, 1.0, 100)

    choice = choose_threshold(val_conf, np.array([0.01, 0.02]), min_coverage=0.95)

    assert choice.threshold is not None
    assert choice.val_coverage >= 0.95


def test_choose_threshold_is_highest_not_lowest() -> None:
    rng = np.random.default_rng(1)
    val_conf = rng.uniform(0.6, 1.0, 1000)  # in-domain: confident
    ood_conf = rng.uniform(0.0, 0.4, 1000)  # out-of-domain: not confident

    choice = choose_threshold(val_conf, ood_conf, min_coverage=0.95)

    # A "lowest threshold" rule would accept everything and reject 0% of OOD.
    assert choice.ood_rejection_tune >= 0.9
    assert choice.val_coverage == pytest.approx(0.95, abs=0.01)


def test_choose_threshold_reports_degenerate_case() -> None:
    same = np.full(100, 0.9)

    choice = choose_threshold(same, same, min_coverage=0.95)

    assert choice.threshold is None
    assert "no threshold" in choice.note


def test_select_model_prefers_f1_then_latency() -> None:
    assert select_model({"a": 0.90, "b": 0.92}, {"a": 1.0, "b": 50.0}) == "b"
    assert select_model({"a": 0.920, "b": 0.917}, {"a": 30.0, "b": 2.0}) == "b"


def test_selection_functions_take_no_test_data() -> None:
    for function in (choose_threshold, select_model, fit_temperature):
        names = inspect.signature(function).parameters
        assert not any("test" in name for name in names), function.__name__

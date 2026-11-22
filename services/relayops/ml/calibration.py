"""Calibration, the out-of-domain threshold and model selection (design §9, ADR 0009).

These decide what "uncertain" means for the agent, so they are pure, small and
exhaustively tested. None of them ever receives test-split data: selection and
thresholds use `val`, temperature uses `calib`.
"""

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy.optimize import minimize_scalar

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]

T_MIN = 0.05
T_MAX = 20.0
SELECTION_F1_TIE = 0.005  # val macro F1 differences below this count as a tie


def softmax(logits: FloatArray, temperature: float = 1.0) -> FloatArray:
    scaled = logits / temperature
    scaled = scaled - scaled.max(axis=1, keepdims=True)  # numerical stability
    exp = np.exp(scaled)
    result: FloatArray = exp / exp.sum(axis=1, keepdims=True)
    return result


def nll(logits: FloatArray, labels: IntArray, temperature: float) -> float:
    """Mean negative log-likelihood of the true labels at a given temperature."""
    probs = softmax(logits, temperature)
    picked = probs[np.arange(len(labels)), labels]
    return float(-np.log(np.clip(picked, 1e-12, None)).mean())


def fit_temperature(logits: FloatArray, labels: IntArray) -> float:
    """One scalar T minimising NLL on the calib split; T = 1 if scaling doesn't help."""
    result = minimize_scalar(
        lambda log_t: nll(logits, labels, float(np.exp(log_t))),
        bounds=(np.log(T_MIN), np.log(T_MAX)),
        method="bounded",
    )
    temperature = float(np.exp(result.x))
    if nll(logits, labels, temperature) >= nll(logits, labels, 1.0):
        return 1.0
    return temperature


def temperature_on_bound(temperature: float, tolerance: float = 1e-3) -> bool:
    """A fitted T at the search limit means the scores were badly scaled; report it."""
    return abs(temperature - T_MIN) < tolerance or abs(temperature - T_MAX) < tolerance * T_MAX


@dataclass(frozen=True)
class ThresholdChoice:
    threshold: float | None
    val_coverage: float
    ood_rejection_tune: float
    note: str


def choose_threshold(
    val_conf: FloatArray, ood_tune_conf: FloatArray, min_coverage: float = 0.95
) -> ThresholdChoice:
    """Highest confidence threshold that still accepts `min_coverage` of in-domain val.

    Raising the threshold rejects more out-of-domain text but also more real requests;
    the highest threshold meeting the coverage target rejects the most OOD text the
    coverage budget allows. Confidence below the threshold means `uncertain`.
    """
    candidates = np.unique(val_conf)[::-1]  # highest first
    for threshold in candidates:
        coverage = float(np.mean(val_conf >= threshold))
        if coverage >= min_coverage:
            rejection = float(np.mean(ood_tune_conf < threshold))
            if rejection == 0.0:
                return ThresholdChoice(
                    None,
                    coverage,
                    0.0,
                    "no threshold rejects any OOD text at the required coverage",
                )
            return ThresholdChoice(
                float(threshold),
                coverage,
                rejection,
                f"highest threshold with val coverage >= {min_coverage:.0%}",
            )
    return ThresholdChoice(None, 0.0, 0.0, "no threshold reaches the required coverage")


def select_model(val_macro_f1: dict[str, float], p95_cpu_ms: dict[str, float]) -> str:
    """Best val macro F1; within SELECTION_F1_TIE of the best, the fastest (p95 CPU) wins."""
    best = max(val_macro_f1.values())
    tied = [name for name, f1 in val_macro_f1.items() if best - f1 < SELECTION_F1_TIE]
    return min(tied, key=lambda name: (p95_cpu_ms[name], name))

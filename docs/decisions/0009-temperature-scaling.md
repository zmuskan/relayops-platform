# 0009 — Temperature scaling for intent-model calibration

**Status:** Accepted, 2026-11-22

## Context
Design §9 originally said calibration uses scikit-learn `CalibratedClassifierCV` with cross-validation inside the training data. Phase 3 compares four models: three scikit-learn models and a fine-tuned transformer. `CalibratedClassifierCV` does not apply to the transformer, and cross-validated calibration of a fine-tuned model would mean training it k extra times on a 4 GB GPU.

## Decision
Calibrate every model the same way: **temperature scaling** (one scalar T, fitted by minimising negative log-likelihood) on a dedicated `calib` split (10% of BANKING77 train, grouped by normalised text). `val` (another 10%) selects the model and the confidence threshold; the official test split is reported for every model and never used to choose. If scaling does not lower NLL on `calib`, T = 1. A T on the search bound is flagged in the report.

## Alternatives considered
- `CalibratedClassifierCV` for the sklearn models plus temperature scaling for the transformer: two methods make ECE comparisons unfair.
- Isotonic regression: more flexible, but needs more calibration data per class (77 classes, ~10 examples each in `calib`) and overfits.

## Consequences
- One calibration method, one comparison; leakage-free because `calib`, `val` and test are disjoint.
- The training data for each model is 80% of train, not 90%; the same for all four models.
- Temperature scaling cannot fix a model's ranking of classes, only its confidence; reported ECE shows how much it helped.

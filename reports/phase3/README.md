# Phase 3 reports

- `intent_comparison.*`, `errors_sample.md`: **historical**, the saved run of 2026-11-22 (GTX 1650 GPU, torch 2.14.1), kept as recorded.
- `reproduction-2026-12-30/`: **reproduced** at commit `9a9da80` from fresh downloads, with the same data split, seeds and settings, on a 4-core CPU (torch 2.15.0). In its list of confident out-of-domain texts, the "genuine banking" column has not been reviewed.

## Historical against reproduced

| Measure | Historical | Reproduced |
|---|---|---|
| Three baselines, all quality metrics | | Identical |
| Selected model | fine-tuned MiniLM, seed 1 | Same |
| Validation macro F1 | 0.9355 | 0.9372 |
| Test macro F1 | 0.9229 | 0.9234 |
| Test macro F1, mean of 3 seeds | 0.9223 ± 0.0028 | 0.9222 ± 0.0013 |
| Correct workflow on the test set | 96.5% | 96.7% |
| Confidence threshold | 0.6528 | 0.6762 |
| Out-of-domain rejection, held-out | 80.3% | 79.8% |
| **Correct workflow on the 10 scenario tickets** | **9** | **7** |

Fine-tuning on a CPU instead of a GPU does not give bit-identical weights, so small differences are expected.

**The scenario tickets did change.** Two failed-transfer tickets, including the flagship one, now get a wrong workflow (`duplicate_charge` and `other`). Both are flagged `uncertain`, as they were before. So the top intent of an uncertain ticket changes between two equally accurate models and must not be used for routing. The one confident mistake, "Sent ₹3,200 on Wednesday, my friend says nothing arrived" classified as `dispute`, is in both runs.

Reproduce with `python tasks.py train-intent --allow-cpu --report-dir <folder>` (one hour on 4 cores). It also replaces the model served by `/classify`.

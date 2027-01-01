# Intent classification comparison

## Data and splits

- Labels: 77. Split seed: 20261122.
- Revision banking77: 1846984189f2bc0ac51c6fc3a600fa9e1714e0c6
- Revision base_model: sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41
- Revision clinc: 155b9c710419136e17307b80d0a13e68cd46b4ec
- Leakage control: BANKING77 train is split stratified and grouped by case/space-folded text, so fit, calib and val share no text. `calib` fits temperature only; `val` selects the model and the threshold only; the official test set is evaluated for every model and never used to choose anything.
- 7 test texts also appear in train; test metrics are reported on the full test and on test minus those texts.

| Part | Rows |
|---|---|
| fit | 7998 |
| calib | 1002 |
| val | 1003 |
| test (official) | 3080 |
| test minus train duplicates | 3073 |
| OOD tune | 392 |
| OOD held-out | 1058 |
| scenario tickets | 10 |

## Model comparison

Latency: one text at a time, 10 warm-up calls, 200 timed calls over the first 200 val texts, 4 CPU threads. GPU latency only where the model ran on a GPU.

| Model | Val macro F1 | Test acc | Test macro F1 | Test weighted F1 | Test-dedup macro F1 | ECE before / after (test) | T | CPU p50 / p95 ms | GPU p50 / p95 ms | Train s |
|---|---|---|---|---|---|---|---|---|---|---|
| tfidf_logreg | 0.9057 | 0.9088 | 0.9089 | 0.9089 | 0.9087 | 0.1078 / 0.0091 | 0.650 | 1.30 / 1.55 | n/a | 20.4 |
| tfidf_linearsvc | 0.9020 | 0.9055 | 0.9056 | 0.9056 | 0.9054 | 0.8040 / 0.0244 | 0.187 | 1.31 / 1.58 | n/a | 2.3 |
| embedding_logreg | 0.9264 | 0.9279 | 0.9278 | 0.9278 | 0.9277 | 0.0814 / 0.0094 | 0.687 | 7.66 / 10.82 | n/a | 23.6 |
| finetuned_minilm (seed 1) **(selected)** | 0.9372 | 0.9234 | 0.9234 | 0.9234 | 0.9232 | 0.0370 / 0.0169 | 0.880 | 5.99 / 8.01 | n/a | 1656.3 |

## Fine-tuned MiniLM across seeds

Seeds: 0, 1, 2. Mean +/- sample standard deviation. The table above shows seed 1, the best on val (best-of-seeds on val is mildly optimistic, so the mean is shown next to it).

| Metric | Mean +/- std |
|---|---|
| val_macro_f1 | 0.9333 +/- 0.0034 |
| test_accuracy | 0.9222 +/- 0.0013 |
| test_macro_f1 | 0.9222 +/- 0.0013 |
| test_weighted_f1 | 0.9222 +/- 0.0013 |
| test_dedup_macro_f1 | 0.9221 +/- 0.0013 |

| Seed | Val macro F1 | Test acc | Test macro F1 |
|---|---|---|---|
| 0 | 0.9306 | 0.9208 | 0.9208 |
| 1 | 0.9372 | 0.9234 | 0.9234 |
| 2 | 0.9321 | 0.9224 | 0.9225 |

## Selection decision

Rule: highest val macro F1; models within 0.005 of the best are tied and the lowest p95 CPU latency wins.
- Within the tie band: finetuned_minilm
- Selected: **finetuned_minilm** (seed 1)

## Threshold for the selected model (finetuned_minilm)

Rule: highest threshold keeping val coverage at or above 95%. Result: highest threshold with val coverage >= 95%.

| Measure | Value |
|---|---|
| Threshold (calibrated confidence) | 0.6762 |
| Val in-domain coverage | 95.0% |
| Test in-domain coverage | 93.9% |
| OOD rejection, tune set | 83.4% |
| OOD rejection, held-out set | 79.8% |
| AUROC in-domain vs OOD, val vs tune | 0.9700 |
| AUROC in-domain vs OOD, test vs held-out | 0.9505 |

## Workflow-level accuracy

Selected model on the official test set: 96.7% of predictions land in the correct workflow, even when the exact intent differs.

## Scenario tickets

Correct workflow: 7/10 (ten hand-built tickets; no percentage claim is made from so few).

| Ticket text | Expected workflow | Predicted intent | Predicted workflow | Confidence | Uncertain | Workflow correct |
|---|---|---|---|---|---|---|
| I transferred ₹8,500 last week. The amount was deducted from my account, but the recipi... | failed_transfer | transaction_charged_twice | duplicate_charge | 0.3493 | yes | no |
| My IMPS of ₹12,000 from last evening still shows pending. | pending_transfer | pending_cash_withdrawal | pending_transfer | 0.5741 | yes | yes |
| My NEFT transfer of ₹75,000 on 11 November failed but the money was taken from my accou... | failed_transfer | cancel_transfer | other | 0.4913 | yes | no |
| Sent ₹3,200 on Wednesday, my friend says nothing arrived. | failed_transfer | wrong_amount_of_cash_received | dispute | 0.8491 | no | no |
| I was charged twice at CityMart on Tuesday evening. | duplicate_charge | transaction_charged_twice | duplicate_charge | 0.9933 | no | yes |
| My card stopped working today. | card_problem | card_not_working | card_problem | 0.9689 | no | yes |
| I don't recognise a ₹6,000 card payment from 12 August. | dispute | card_payment_not_recognised | dispute | 0.9751 | no | yes |
| I don't recognise a ₹6,000 card payment from 1 June. | dispute | card_payment_not_recognised | dispute | 0.9781 | no | yes |
| Still waiting for my ₹2,000 UPI transfer from 10 November to be returned. | failed_transfer | top_up_reverted | failed_transfer | 0.3966 | yes | yes |
| My payment didn't go through, please help. | failed_transfer | declined_card_payment | failed_transfer | 0.8974 | no | yes |

## Top-10 confusions (selected model, test)

| True | Predicted | Count |
|---|---|---|
| card_delivery_estimate | card_arrival | 5 |
| card_payment_not_recognised | direct_debit_payment_not_recognised | 4 |
| pin_blocked | change_pin | 4 |
| transfer_not_received_by_recipient | failed_transfer | 4 |
| why_verify_identity | verify_my_identity | 4 |
| balance_not_updated_after_bank_transfer | transfer_not_received_by_recipient | 3 |
| balance_not_updated_after_bank_transfer | transfer_timing | 3 |
| card_arrival | card_delivery_estimate | 3 |
| compromised_card | lost_or_stolen_card | 3 |
| declined_transfer | declined_card_payment | 3 |

## Per-class recall, worst 10 (selected model, test)

| Intent | Recall |
|---|---|
| declined_transfer | 72.5% |
| pending_transfer | 72.5% |
| topping_up_by_card | 77.5% |
| balance_not_updated_after_bank_transfer | 82.5% |
| card_payment_not_recognised | 82.5% |
| transfer_not_received_by_recipient | 82.5% |
| card_acceptance | 85.0% |
| compromised_card | 85.0% |
| declined_card_payment | 85.0% |
| direct_debit_payment_not_recognised | 85.0% |

## Sampled errors

30 seeded-random test errors of the selected model are listed in `errors_sample.md`.

## Hand audit: highest-confidence OOD tune texts

The 20 out-of-domain tune texts the selected model is most confident about. Each is checked by hand for being a genuine banking request. The held-out set is never filtered.

| # | Text | Confidence | Genuinely banking? (fill in) |
|---|---|---|---|
| 1 | how do i change my billing address | 0.9862 |  |
| 2 | can you restart my phone | 0.9810 |  |
| 3 | what is apple's stock | 0.9808 |  |
| 4 | what is the largest state in the us | 0.9776 |  |
| 5 | how can i root an android phone | 0.9644 |  |
| 6 | is android better than iphone | 0.9481 |  |
| 7 | what's the average battery life of an android phone | 0.9442 |  |
| 8 | how is crypto legal | 0.9440 |  |
| 9 | how expensive is an apple share | 0.9417 |  |
| 10 | how old are rick ad morty | 0.9412 |  |
| 11 | is va treatment free for veterans | 0.9391 |  |
| 12 | which nations are not democratic | 0.9335 |  |
| 13 | how many generations of pokemon are there now | 0.9217 |  |
| 14 | what's the best crypto to buy in 2019 | 0.9178 |  |
| 15 | you want to know about current time now | 0.9140 |  |
| 16 | how long will it take me to pay off my card if i pay an extra $50 a month over the minimum | 0.9139 |  |
| 17 | how long is winter | 0.9020 |  |
| 18 | how long does it take to become an architect | 0.8969 |  |
| 19 | Tell me a short riddle for children. | 0.8830 |  |
| 20 | where does cannabis originate from | 0.8748 |  |

Genuine banking requests among the 20: _to be filled in after review_

## Run details

- Git commit: 6cf702fbfc64f3112d877024f07fc1764b4ec006-dirty
- Created: 2027-01-01T11:15:08.499723+00:00
- MLflow run: 63a3d89f2639404882fc0eedc1e0cc4e
- Wall time: 5799 s
- Libraries: mlflow 3.18.0, numpy 2.5.5, scikit-learn 1.9.1, sentence-transformers 6.3.0, torch 2.15.0+cpu, transformers 5.24.0
- Runs are seeded, not bit-identical: GPU kernels are not fully deterministic, so a rerun can differ in the last digits.

## Attribution

Out-of-domain texts: CLINC150 (Larson et al., 2019, 'An Evaluation Dataset for Intent Classification and Out-of-Scope Prediction'), licence CC BY 3.0, revision 155b9c710419136e17307b80d0a13e68cd46b4ec.
In-domain data: BANKING77 (PolyAI), licence CC BY 4.0.

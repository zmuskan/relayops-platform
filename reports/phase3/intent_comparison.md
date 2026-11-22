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
| tfidf_logreg | 0.9057 | 0.9088 | 0.9089 | 0.9089 | 0.9087 | 0.1078 / 0.0091 | 0.650 | 1.18 / 1.35 | n/a | 17.2 |
| tfidf_linearsvc | 0.9020 | 0.9055 | 0.9056 | 0.9056 | 0.9054 | 0.8040 / 0.0244 | 0.187 | 1.21 / 1.37 | n/a | 1.8 |
| embedding_logreg | 0.9264 | 0.9279 | 0.9278 | 0.9278 | 0.9277 | 0.0814 / 0.0094 | 0.687 | 8.76 / 9.96 | n/a | 26.8 |
| finetuned_minilm (seed 1) **(selected)** | 0.9355 | 0.9227 | 0.9229 | 0.9229 | 0.9227 | 0.0389 / 0.0149 | 0.874 | 7.57 / 9.38 | 5.62 / 8.17 | 286.2 |

## Fine-tuned MiniLM across seeds

Seeds: 0, 1, 2. Mean +/- sample standard deviation. The table above shows seed 1, the best on val (best-of-seeds on val is mildly optimistic, so the mean is shown next to it).

| Metric | Mean +/- std |
|---|---|
| val_macro_f1 | 0.9308 +/- 0.0045 |
| test_accuracy | 0.9222 +/- 0.0028 |
| test_macro_f1 | 0.9223 +/- 0.0028 |
| test_weighted_f1 | 0.9223 +/- 0.0028 |
| test_dedup_macro_f1 | 0.9221 +/- 0.0028 |

| Seed | Val macro F1 | Test acc | Test macro F1 |
|---|---|---|---|
| 0 | 0.9304 | 0.9192 | 0.9192 |
| 1 | 0.9355 | 0.9227 | 0.9229 |
| 2 | 0.9265 | 0.9247 | 0.9248 |

## Selection decision

Rule: highest val macro F1; models within 0.005 of the best are tied and the lowest p95 CPU latency wins.
- Within the tie band: finetuned_minilm
- Selected: **finetuned_minilm** (seed 1)

## Threshold for the selected model (finetuned_minilm)

Rule: highest threshold keeping val coverage at or above 95%. Result: highest threshold with val coverage >= 95%.

| Measure | Value |
|---|---|
| Threshold (calibrated confidence) | 0.6528 |
| Val in-domain coverage | 95.0% |
| Test in-domain coverage | 94.5% |
| OOD rejection, tune set | 80.1% |
| OOD rejection, held-out set | 80.3% |
| AUROC in-domain vs OOD, val vs tune | 0.9682 |
| AUROC in-domain vs OOD, test vs held-out | 0.9497 |

## Workflow-level accuracy

Selected model on the official test set: 96.5% of predictions land in the correct workflow, even when the exact intent differs.

## Scenario tickets

Correct workflow: 9/10 (ten hand-built tickets; no percentage claim is made from so few).

| Ticket text | Expected workflow | Predicted intent | Predicted workflow | Confidence | Uncertain | Workflow correct |
|---|---|---|---|---|---|---|
| I transferred ₹8,500 last week. The amount was deducted from my account, but the recipi... | failed_transfer | reverted_card_payment? | failed_transfer | 0.3263 | yes | yes |
| My IMPS of ₹12,000 from last evening still shows pending. | pending_transfer | pending_cash_withdrawal | pending_transfer | 0.7114 | no | yes |
| My NEFT transfer of ₹75,000 on 11 November failed but the money was taken from my accou... | failed_transfer | failed_transfer | failed_transfer | 0.3622 | yes | yes |
| Sent ₹3,200 on Wednesday, my friend says nothing arrived. | failed_transfer | wrong_amount_of_cash_received | dispute | 0.8826 | no | no |
| I was charged twice at CityMart on Tuesday evening. | duplicate_charge | transaction_charged_twice | duplicate_charge | 0.9940 | no | yes |
| My card stopped working today. | card_problem | card_not_working | card_problem | 0.9644 | no | yes |
| I don't recognise a ₹6,000 card payment from 12 August. | dispute | card_payment_not_recognised | dispute | 0.9639 | no | yes |
| I don't recognise a ₹6,000 card payment from 1 June. | dispute | card_payment_not_recognised | dispute | 0.9665 | no | yes |
| Still waiting for my ₹2,000 UPI transfer from 10 November to be returned. | failed_transfer | transfer_not_received_by_recipient | failed_transfer | 0.4493 | yes | yes |
| My payment didn't go through, please help. | failed_transfer | declined_card_payment | failed_transfer | 0.9179 | no | yes |

## Top-10 confusions (selected model, test)

| True | Predicted | Count |
|---|---|---|
| pending_transfer | transfer_not_received_by_recipient | 5 |
| card_arrival | card_delivery_estimate | 4 |
| fiat_currency_support | exchange_via_app | 4 |
| transfer_not_received_by_recipient | failed_transfer | 4 |
| why_verify_identity | verify_my_identity | 4 |
| balance_not_updated_after_bank_transfer | transfer_timing | 3 |
| card_delivery_estimate | card_arrival | 3 |
| compromised_card | lost_or_stolen_card | 3 |
| declined_transfer | failed_transfer | 3 |
| direct_debit_payment_not_recognised | cash_withdrawal_not_recognised | 3 |

## Per-class recall, worst 10 (selected model, test)

| Intent | Recall |
|---|---|
| pending_transfer | 70.0% |
| declined_transfer | 75.0% |
| balance_not_updated_after_bank_transfer | 80.0% |
| topping_up_by_card | 80.0% |
| transfer_not_received_by_recipient | 80.0% |
| card_acceptance | 85.0% |
| card_payment_not_recognised | 85.0% |
| direct_debit_payment_not_recognised | 85.0% |
| fiat_currency_support | 85.0% |
| get_disposable_virtual_card | 85.0% |

## Sampled errors

30 seeded-random test errors of the selected model are listed in `errors_sample.md`.

## Hand audit: highest-confidence OOD tune texts

The 20 out-of-domain tune texts the selected model is most confident about. Each is checked by hand for being a genuine banking request. The held-out set is never filtered.

| # | Text | Confidence | Genuinely banking? (fill in) |
|---|---|---|---|
| 1 | how do i change my billing address | 0.9895 | yes (edit_personal_details-like) |
| 2 | can you restart my phone | 0.9858 | no |
| 3 | how long will it take me to pay off my card if i pay an extra $50 a month over the minimum | 0.9815 | yes (credit-card repayment; finance, outside BANKING77's scope) |
| 4 | what is apple's stock | 0.9812 | no |
| 5 | how can i root an android phone | 0.9695 | no |
| 6 | how expensive is an apple share | 0.9553 | no |
| 7 | what is the largest state in the us | 0.9528 | no |
| 8 | how old are rick ad morty | 0.9498 | no |
| 9 | how is crypto legal | 0.9493 | no |
| 10 | is va treatment free for veterans | 0.9348 | no |
| 11 | where does cannabis originate from | 0.9334 | no |
| 12 | you want to know about current time now | 0.9305 | no |
| 13 | what is the current market trend | 0.9121 | no |
| 14 | Tell me a short riddle for children. | 0.8986 | no |
| 15 | good morning | 0.8979 | no |
| 16 | what's the average battery life of an android phone | 0.8876 | no |
| 17 | how many generations of pokemon are there now | 0.8851 | no |
| 18 | can you check my privacy online settting | 0.8668 | no |
| 19 | which nations are not democratic | 0.8592 | no |
| 20 | how long does it take to become an architect | 0.8584 | no |

Genuine banking requests among the 20: **2** (#1, #3), reviewed by the lead engineer on 2026-11-22. The other 18 are true out-of-domain texts the model is over-confident about; the held-out rejection rate above is reported unfiltered.

## Run history

An earlier full run (MLflow, 2026-11-22 18:45) trained M4 for 5 epochs with fp16. Its training loss was still falling at the last epoch (1.15) and it reached val macro F1 0.8163, so it was stopped and not used. Measured on the GTX 1650, fp16 autocast took 115 ms/step versus 37 ms/step in fp32 (no tensor cores). Ruling before this run: fp32, 15 epochs, decided from training loss only. That run's MLflow records are kept.

## Run details

- Git commit: b20d7a8f793b8422f179955a1d5e8f77c588c2bc
- Created: 2026-11-22T14:22:38.399043+00:00
- MLflow run: 49795d7106a542e4a7ecadf8ca34eb7b
- Wall time: 958 s
- Libraries: mlflow 3.18.0, numpy 2.5.5, scikit-learn 1.9.1, sentence-transformers 6.3.0, torch 2.14.1+cu126, transformers 5.24.0
- Runs are seeded, not bit-identical: GPU kernels are not fully deterministic, so a rerun can differ in the last digits.

## Attribution

Out-of-domain texts: CLINC150 (Larson et al., 2019, 'An Evaluation Dataset for Intent Classification and Out-of-Scope Prediction'), licence CC BY 3.0, revision 155b9c710419136e17307b80d0a13e68cd46b4ec.
In-domain data: BANKING77 (PolyAI), licence CC BY 4.0.

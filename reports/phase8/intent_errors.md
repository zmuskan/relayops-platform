# Intent classifier: error analysis

Model `finetuned_minilm` `63a3d89f2639404882fc0eedc1e0cc4e`, trained 2027-01-01, threshold 0.6762, temperature 0.8799. Evaluation commit `07832f11e35ff10c682c38c5ef6e0e586c729dad`. Nothing was retrained. Full 77 × 77 matrix: [intent_confusion.csv](intent_confusion.csv).

BANKING77 test set: macro F1 **0.9234**, accuracy 0.9234, calibration error 0.0169. Off-topic texts held back: 79.8%.

## What reaches the rules

Bank tickets are hand-written in the words of Indian customers (UPI, NEFT, ₹, some Hindi). Their author also built this system, so they are an indication, not a sample of real tickets.

| Measure | BANKING77 test | Bank tickets |
|---|---|---|
| Texts | 3080 | 80 |
| Right intent | 92.3% | 46.2% |
| Right workflow | 96.7% | 60.0% |
| Marked uncertain | 6.1% | 42.5% |
| Wrong workflow | 101 | 32 |
| … held back as uncertain | 44 | 18 |
| … **let through as certain** | 57 | 14 |
| Share of certain answers with a wrong workflow | 2.0% | 30.4% |

Vague or off-topic tickets marked uncertain: 9 of 10.

### Bank tickets by intent

| Intent | Texts | Right workflow | Uncertain |
|---|---|---|---|
| transfer_not_received_by_recipient | 8 | 4 | 4 |
| failed_transfer | 8 | 4 | 5 |
| pending_transfer | 8 | 4 | 5 |
| transaction_charged_twice | 8 | 5 | 3 |
| card_not_working | 8 | 3 | 2 |
| pin_blocked | 8 | 8 | 2 |
| card_payment_not_recognised | 8 | 6 | 6 |
| Refund_not_showing_up | 8 | 7 | 1 |
| verify_my_identity | 8 | 4 | 5 |
| lost_or_stolen_card | 8 | 3 | 1 |

Certain mistakes on bank tickets:

| Intent | Taken for | Workflow | Count |
|---|---|---|---|
| card_not_working | direct_debit_payment_not_recognised | card_problem → dispute | 2 |
| lost_or_stolen_card | direct_debit_payment_not_recognised | card_problem → dispute | 2 |
| card_not_working | declined_card_payment | card_problem → failed_transfer | 1 |
| card_not_working | declined_cash_withdrawal | card_problem → failed_transfer | 1 |
| failed_transfer | direct_debit_payment_not_recognised | failed_transfer → dispute | 1 |
| failed_transfer | wrong_amount_of_cash_received | failed_transfer → dispute | 1 |
| lost_or_stolen_card | automatic_top_up | card_problem → other | 1 |
| lost_or_stolen_card | card_payment_not_recognised | card_problem → dispute | 1 |
| pending_transfer | transfer_not_received_by_recipient | pending_transfer → failed_transfer | 1 |
| transaction_charged_twice | direct_debit_payment_not_recognised | duplicate_charge → dispute | 1 |
| transfer_not_received_by_recipient | cash_withdrawal_not_recognised | failed_transfer → dispute | 1 |
| transfer_not_received_by_recipient | wrong_amount_of_cash_received | failed_transfer → dispute | 1 |

## Workflows, test set

All answers:

| Right ↓ / said → | failed_transfer | pending_transfer | duplicate_charge | card_problem | refund | verification | dispute | other |
|---|---|---|---|---|---|---|---|---|
| failed_transfer | 342 | 7 | 3 | 3 | 0 | 0 | 1 | 4 |
| pending_transfer | 8 | 181 | 1 | 0 | 0 | 0 | 1 | 9 |
| duplicate_charge | 0 | 0 | 78 | 0 | 0 | 0 | 1 | 1 |
| card_problem | 4 | 0 | 0 | 784 | 0 | 1 | 1 | 10 |
| refund | 0 | 0 | 1 | 0 | 79 | 0 | 0 | 0 |
| verification | 0 | 0 | 0 | 0 | 0 | 199 | 0 | 1 |
| dispute | 5 | 0 | 0 | 2 | 1 | 0 | 228 | 4 |
| other | 9 | 7 | 1 | 9 | 1 | 0 | 5 | 1088 |

Only the certain ones, which the agent acts on:

| Right ↓ / said → | failed_transfer | pending_transfer | duplicate_charge | card_problem | refund | verification | dispute | other |
|---|---|---|---|---|---|---|---|---|
| failed_transfer | 314 | 5 | 2 | 1 | 0 | 0 | 1 | 2 |
| pending_transfer | 3 | 174 | 1 | 0 | 0 | 0 | 0 | 6 |
| duplicate_charge | 0 | 0 | 77 | 0 | 0 | 0 | 1 | 1 |
| card_problem | 2 | 0 | 0 | 742 | 0 | 0 | 0 | 7 |
| refund | 0 | 0 | 1 | 0 | 78 | 0 | 0 | 0 |
| verification | 0 | 0 | 0 | 0 | 0 | 192 | 0 | 0 |
| dispute | 3 | 0 | 0 | 2 | 1 | 0 | 211 | 3 |
| other | 2 | 4 | 1 | 4 | 1 | 0 | 3 | 1046 |

Most frequent certain mistakes (of 46 pairs):

| Intent | Taken for | Workflow | Count |
|---|---|---|---|
| balance_not_updated_after_bank_transfer | transfer_timing | pending_transfer → other | 3 |
| balance_not_updated_after_bank_transfer | transfer_not_received_by_recipient | pending_transfer → failed_transfer | 2 |
| beneficiary_not_allowed | transfer_into_account | failed_transfer → other | 2 |
| card_acceptance | country_support | card_problem → other | 2 |
| card_payment_not_recognised | compromised_card | dispute → card_problem | 2 |
| declined_transfer | transaction_charged_twice | failed_transfer → duplicate_charge | 2 |
| get_disposable_virtual_card | disposable_card_limits | card_problem → other | 2 |
| pending_transfer | transfer_timing | pending_transfer → other | 2 |
| transfer_not_received_by_recipient | balance_not_updated_after_bank_transfer | failed_transfer → pending_transfer | 2 |
| wrong_amount_of_cash_received | declined_cash_withdrawal | dispute → failed_transfer | 2 |
| balance_not_updated_after_cheque_or_cash_deposit | balance_not_updated_after_bank_transfer | other → pending_transfer | 1 |
| balance_not_updated_after_cheque_or_cash_deposit | reverted_card_payment? | other → failed_transfer | 1 |
| balance_not_updated_after_cheque_or_cash_deposit | top_up_reverted | other → failed_transfer | 1 |
| cancel_transfer | request_refund | other → refund | 1 |
| card_payment_fee_charged | direct_debit_payment_not_recognised | other → dispute | 1 |

## Weakest 15 of 77 intents

| Intent | Precision | Recall | F1 | Uncertain | Most often taken for |
|---|---|---|---|---|---|
| transfer_not_received_by_recipient | 0.767 | 0.825 | 0.795 | 10.0% | failed_transfer |
| pending_transfer | 0.906 | 0.725 | 0.806 | 17.5% | transfer_timing |
| balance_not_updated_after_bank_transfer | 0.805 | 0.825 | 0.815 | 7.5% | transfer_timing |
| topping_up_by_card | 0.861 | 0.775 | 0.816 | 20.0% | pending_top_up |
| declined_transfer | 0.967 | 0.725 | 0.829 | 10.0% | declined_card_payment |
| card_payment_not_recognised | 0.846 | 0.825 | 0.835 | 15.0% | direct_debit_payment_not_recognised |
| declined_card_payment | 0.829 | 0.850 | 0.840 | 12.5% | reverted_card_payment? |
| failed_transfer | 0.771 | 0.925 | 0.841 | 15.0% | reverted_card_payment? |
| direct_debit_payment_not_recognised | 0.850 | 0.850 | 0.850 | 7.5% | cash_withdrawal_not_recognised |
| top_up_failed | 0.850 | 0.850 | 0.850 | 7.5% | top_up_reverted |
| transfer_timing | 0.818 | 0.900 | 0.857 | 7.5% | transfer_not_received_by_recipient |
| reverted_card_payment? | 0.837 | 0.900 | 0.867 | 10.0% | declined_card_payment |
| compromised_card | 0.895 | 0.850 | 0.872 | 17.5% | lost_or_stolen_card |
| card_arrival | 0.857 | 0.900 | 0.878 | 7.5% | card_delivery_estimate |
| fiat_currency_support | 0.857 | 0.900 | 0.878 | 10.0% | exchange_via_app |

## Calibration

| Confidence from | Texts | Mean confidence | Accuracy |
|---|---|---|---|
| 0.1 | 2 | 0.171 | 0.500 |
| 0.2 | 12 | 0.260 | 0.583 |
| 0.3 | 22 | 0.360 | 0.318 |
| 0.4 | 41 | 0.453 | 0.390 |
| 0.5 | 63 | 0.553 | 0.556 |
| 0.6 | 64 | 0.649 | 0.406 |
| 0.7 | 82 | 0.757 | 0.622 |
| 0.8 | 209 | 0.861 | 0.856 |
| 0.9 | 2585 | 0.972 | 0.976 |

## Other thresholds

Chosen on validation data, measured on test data. The one in use keeps 95%.

| Validation kept | Threshold | Test uncertain | Certain and wrong workflow | Bank tickets uncertain | Bank tickets certain and wrong | Off-topic held back |
|---|---|---|---|---|---|---|
| 99% | 0.454 | 1.8% | 86 | 20.0% | 21 | 58.9% |
| 97% | 0.558 | 3.5% | 73 | 31.2% | 18 | 71.0% |
| 95% | 0.677 | 6.1% | 57 | 42.5% | 14 | 79.9% |
| 90% | 0.849 | 11.5% | 33 | 53.8% | 10 | 90.5% |
| 85% | 0.917 | 18.1% | 25 | 63.7% | 6 | 94.5% |
| 80% | 0.941 | 24.0% | 20 | 65.0% | 5 | 95.5% |

## Would more data or balancing help?

Training classes hold 27 to 149 texts. Rank correlation of class size with recall: -0.10 (p = 0.39).

A fast stand-in model (frozen embeddings), trained in four ways. The bank tickets used for training and for measuring are different halves, by the same author.

| Variant | Training texts | Val F1 | Test F1 | Right workflow, bank tickets |
|---|---|---|---|---|
| as trained today | 7998 | 0.9264 | 0.9278 | 26 of 40 |
| balanced classes | 7998 | 0.9308 | 0.9281 | 26 of 40 |
| with 40 bank tickets added | 8038 | 0.9277 | 0.9272 | 26 of 40 |
| the same 40, each 10 times | 8398 | 0.9275 | 0.9256 | 29 of 40 |

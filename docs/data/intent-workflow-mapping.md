# BANKING77 intent to workflow mapping

Mapping from the 77 BANKING77 labels to the eight agent workflows. **Approved by the product owner as drafted on 2026-11-22.** The judgement calls below are recorded for transparency.

| Workflow | Intents | Count |
|---|---|---:|
| failed_transfer | beneficiary_not_allowed, declined_card_payment, declined_cash_withdrawal, declined_transfer, failed_transfer, reverted_card_payment?, top_up_failed, top_up_reverted, transfer_not_received_by_recipient | 9 |
| pending_transfer | balance_not_updated_after_bank_transfer, pending_card_payment, pending_cash_withdrawal, pending_top_up, pending_transfer | 5 |
| duplicate_charge | extra_charge_on_statement, transaction_charged_twice | 2 |
| card_problem | activate_my_card, atm_support, card_about_to_expire, card_acceptance, card_arrival, card_delivery_estimate, card_linking, card_not_working, card_swallowed, change_pin, compromised_card, contactless_not_working, get_disposable_virtual_card, get_physical_card, getting_spare_card, getting_virtual_card, lost_or_stolen_card, order_physical_card, pin_blocked, virtual_card_not_working | 20 |
| refund | Refund_not_showing_up, request_refund | 2 |
| verification | unable_to_verify_identity, verify_my_identity, verify_source_of_funds, verify_top_up, why_verify_identity | 5 |
| dispute | card_payment_not_recognised, card_payment_wrong_exchange_rate, cash_withdrawal_not_recognised, direct_debit_payment_not_recognised, wrong_amount_of_cash_received, wrong_exchange_rate_for_cash_withdrawal | 6 |
| other | age_limit, apple_pay_or_google_pay, automatic_top_up, balance_not_updated_after_cheque_or_cash_deposit, cancel_transfer, card_payment_fee_charged, cash_withdrawal_charge, country_support, disposable_card_limits, edit_personal_details, exchange_charge, exchange_rate, exchange_via_app, fiat_currency_support, lost_or_stolen_phone, passcode_forgotten, receiving_money, supported_cards_and_currencies, terminate_account, top_up_by_bank_transfer_charge, top_up_by_card_charge, top_up_by_cash_or_cheque, top_up_limits, topping_up_by_card, transfer_fee_charged, transfer_into_account, transfer_timing, visa_or_mastercard | 28 |

## Judgement calls

- `beneficiary_not_allowed` → `failed_transfer`: treated as an attempted transfer blocked from reaching the recipient.
- `balance_not_updated_after_bank_transfer` → `pending_transfer`: interpreted as an inbound bank transfer not yet reflected in the balance.
- `card_acceptance` → `card_problem`: treated as a card usability issue based on acceptance at merchants.
- `card_payment_wrong_exchange_rate` → `dispute`: interpreted as a customer disputing the amount applied to a card transaction.
- `declined_card_payment` → `failed_transfer`: grouped with declined payments that did not complete.
- `declined_cash_withdrawal` → `failed_transfer`: grouped with declined payment attempts that did not complete.
- `extra_charge_on_statement` → `duplicate_charge`: treated as an unexpected extra fee, closest to the duplicate/extra charge workflow.
- `get_disposable_virtual_card` → `card_problem`: card acquisition is included in the card workflow even though it is not a fault.
- `get_physical_card` → `card_problem`: card acquisition is included in the card workflow even though it is not a fault.
- `getting_spare_card` → `card_problem`: card acquisition is included in the card workflow even though it is not a fault.
- `getting_virtual_card` → `card_problem`: card acquisition is included in the card workflow even though it is not a fault.
- `lost_or_stolen_phone` → `other`: the card problem definition covers cards, while this label concerns a phone.
- `pending_card_payment` → `pending_transfer`: interpreted as a payment still pending, per the pending-payment workflow meaning.
- `pending_cash_withdrawal` → `pending_transfer`: interpreted as a withdrawal still pending, per the pending-payment workflow meaning.
- `reverted_card_payment?` → `failed_transfer`: treated as a reverted payment that did not complete.
- `top_up_failed` → `failed_transfer`: treated as a failed payment attempt.
- `top_up_reverted` → `failed_transfer`: treated as a payment reversal.
- `transfer_fee_charged` → `other`: the label does not say the fee was charged twice.
- `wrong_amount_of_cash_received` → `dispute`: treated as a disputed cash transaction amount.
- `wrong_exchange_rate_for_cash_withdrawal` → `dispute`: treated as a dispute over the amount applied to a cash withdrawal.

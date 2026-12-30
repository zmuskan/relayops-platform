# Sampled errors (finetuned_minilm, test)

Seeded random sample of misclassified official-test texts.

| Text | True intent | Predicted intent | Confidence |
|---|---|---|---|
| Can I link another card to my account? | card_linking | getting_spare_card | 0.5176 |
| My account was charged for a withdraw I tried to make that was decline. | pending_cash_withdrawal | cash_withdrawal_charge | 0.9754 |
| When will the card arrive? | card_delivery_estimate | card_arrival | 0.7112 |
| OMG!  I'm trying to load my card and it wont top up!  I desperately need the money eith... | pending_top_up | topping_up_by_card | 0.6195 |
| transaction failed? | transfer_not_received_by_recipient | failed_transfer | 0.9515 |
| I sent some money and the receiver can't access it. | transfer_not_received_by_recipient | failed_transfer | 0.8529 |
| Can I use my card for payment all over the world? | card_acceptance | country_support | 0.8375 |
| I have paid money into my account but it doesn't show. | balance_not_updated_after_cheque_or_cash_deposit | reverted_card_payment? | 0.6771 |
| I do not have what is required to prove my identity | unable_to_verify_identity | why_verify_identity | 0.6045 |
| What major card payments are accepted? | visa_or_mastercard | supported_cards_and_currencies | 0.6334 |
| Can I top up using my car? | topping_up_by_card | automatic_top_up | 0.4139 |
| I am missing some funds from my account - I tried to transfer them using my credit card... | topping_up_by_card | transfer_not_received_by_recipient | 0.6039 |
| What can I use a virtual disposable card for? | disposable_card_limits | get_disposable_virtual_card | 0.9178 |
| Can I dispute a payment even if I notice it several weeks after it was made? | direct_debit_payment_not_recognised | card_payment_not_recognised | 0.4949 |
| I was double charged, and the second charge is showing as "pending". How long will it b... | pending_card_payment | transaction_charged_twice | 0.9932 |
| I was mugged and everything taken.  What do I do to protect my account? | lost_or_stolen_phone | compromised_card | 0.5722 |
| I wasn't charged the correct amount for an item I purchased, how can I fix this? | request_refund | extra_charge_on_statement | 0.7116 |
| How can I fix my card, it got declined twice. | declined_transfer | transaction_charged_twice | 0.9846 |
| Why was I unable to do a transfer? | declined_transfer | failed_transfer | 0.6097 |
| My card was not accepted. | declined_card_payment | card_not_working | 0.8412 |
| How long can I expect a transfer to pend for? | pending_transfer | transfer_timing | 0.8342 |
| I was taking out funds and was unable to regain my card. | card_swallowed | declined_cash_withdrawal | 0.8603 |
| WTF??? I tried to withdraw some money at a Metro bank on High St. Kensington and withou... | card_swallowed | declined_cash_withdrawal | 0.3904 |
| May I receive a different card pin | change_pin | get_physical_card | 0.4957 |
| Why did I get charged for something I bought online? Even though it was international, ... | transfer_fee_charged | card_payment_wrong_exchange_rate | 0.6883 |
| Is it possible for me to get money out in a different currency? | receiving_money | fiat_currency_support | 0.5462 |
| Why hasn't my transfer been made? | failed_transfer | transfer_not_received_by_recipient | 0.4782 |
| Can i get a throw away card | get_disposable_virtual_card | order_physical_card | 0.2629 |
| how many transactions can i make with a disposable card | get_disposable_virtual_card | disposable_card_limits | 0.9617 |
| I need to verify my identity | verify_my_identity | why_verify_identity | 0.8510 |

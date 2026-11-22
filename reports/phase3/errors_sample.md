# Sampled errors (finetuned_minilm, test)

Seeded random sample of misclassified official-test texts.

| Text | True intent | Predicted intent | Confidence |
|---|---|---|---|
| How do I know when my card will arrive? | card_arrival | card_delivery_estimate | 0.6516 |
| Hi, I don't think your exchange rate is right. I need you to check the official interba... | card_payment_wrong_exchange_rate | exchange_rate | 0.4681 |
| How do I change currencies to euros? | fiat_currency_support | exchange_via_app | 0.8077 |
| Can you tell me what the transfer policy is? | top_up_by_bank_transfer_charge | transfer_into_account | 0.4763 |
| how long do money transfers take? | transfer_not_received_by_recipient | balance_not_updated_after_bank_transfer | 0.3499 |
| transaction failed? | transfer_not_received_by_recipient | failed_transfer | 0.9448 |
| Which forms of currency are accepted? | supported_cards_and_currencies | fiat_currency_support | 0.7847 |
| The app wouldn't accept my top up. | top_up_reverted | top_up_failed | 0.9556 |
| What other methods are there to verify my identity? | why_verify_identity | verify_my_identity | 0.9524 |
| What major card payments are accepted? | visa_or_mastercard | supported_cards_and_currencies | 0.6420 |
| Can I top up using my car? | topping_up_by_card | automatic_top_up | 0.2688 |
| how can i top up? | topping_up_by_card | transfer_into_account | 0.3260 |
| What can I use a virtual disposable card for? | disposable_card_limits | get_disposable_virtual_card | 0.9207 |
| Someone has taken my money and I don't know who | direct_debit_payment_not_recognised | cash_withdrawal_not_recognised | 0.9580 |
| I was mugged and everything taken.  What do I do to protect my account? | lost_or_stolen_phone | compromised_card | 0.4077 |
| Someone stole my cards! | lost_or_stolen_phone | lost_or_stolen_card | 0.8148 |
| Good morning. I tried to make a purchase with my credit card last night and again this ... | declined_transfer | declined_card_payment | 0.8742 |
| The card got declined twice when I tried to use it to buy something online yesterday. | declined_transfer | transaction_charged_twice | 0.9223 |
| Trouble transferring transaction contact for help | declined_transfer | failed_transfer | 0.7079 |
| Why is my transfer not done yet? | pending_transfer | transfer_not_received_by_recipient | 0.4232 |
| How do I retrieve my card from the machine? | card_swallowed | lost_or_stolen_card | 0.8387 |
| WTF??? I tried to withdraw some money at a Metro bank on High St. Kensington and withou... | card_swallowed | declined_cash_withdrawal | 0.4729 |
| How long until my transfer goes through? | transfer_timing | pending_transfer | 0.5772 |
| I had a transfer blocked | beneficiary_not_allowed | failed_transfer | 0.6252 |
| I was charged for something I didn't expect | transfer_fee_charged | card_payment_not_recognised | 0.6840 |
| Can you help me figure out what's happening? I'm trying to transfer money to a friend b... | failed_transfer | reverted_card_payment? | 0.3003 |
| How do I top up my card? | transfer_into_account | topping_up_by_card | 0.9588 |
| Can i get a throw away card | get_disposable_virtual_card | card_swallowed | 0.2080 |
| how many transactions can i make with a disposable card | get_disposable_virtual_card | disposable_card_limits | 0.9629 |
| I need to verify my identity | verify_my_identity | why_verify_identity | 0.8721 |

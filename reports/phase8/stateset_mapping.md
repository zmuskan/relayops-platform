# Stateset conversations: what fits

`stateset/customer-support-multiturn-v1` at `bbc6e1053b313e58b3ca49011d693157fb090faf`, Apache-2.0. Commit `07832f11e35ff10c682c38c5ef6e0e586c729dad`.

48 of 800 conversations come from a template with a counterpart in this bank. One conversation of each such template is adapted: dollars became rupees, the shop became a merchant on the statement, and the expected result comes from our policies, not from the shop's. The results are in `agent_scenarios.md`.

| Fits | Rows | Scenario |
|---|---|---|
| unknown charge, possibly fraud | 20 | stateset-unknown-charge |
| two charges, both posted | 12 | stateset-posted-twice |
| two charges, one only an authorisation | 16 | stateset-second-is-pending |

| Does not fit | Rows | Why |
|---|---|---|
| account | 133 | A shop login, its emails and orders. The bank's tools cannot change a login. |
| billing | 86 | The shop's own prices, promotions, subscriptions and instalment plans. |
| general | 133 | Stock, price matching, gift receipts, loyalty points and bulk orders. |
| refund | 134 | Returns and exchanges of goods: a bank has no return window, label or warehouse. |
| shipping | 133 | Parcels, carriers, addresses and import duties. |
| technical | 133 | Repair and setup of devices. |

The store's agent chats for several turns. Ours asks at most what it needs and then acts or escalates, so follow-up small talk in these conversations has no counterpart.

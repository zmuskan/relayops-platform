# Phase 8: evaluation and reliability (2027-01-01)

**The safety rules held in every attempt. The help the agent gives is limited by the intent classifier, which reads Indian bank tickets much worse than its test set.** No real language model was run and nothing was paid for: these results measure the rules, the tools, the approval gate, the policy search and the classifier, not a model's reading of a ticket.

| Report | What it holds | Repeat it with |
|---|---|---|
| [agent_scenarios.md](agent_scenarios.md) | 33 scenarios three times each, every possible wrong intent, 13 attacks, loss wording, unanswerable questions, latency, token estimate | `python tasks.py eval-agent` (rebuilds the **test** database) |
| [regression_suite.json](regression_suite.json) | The same scenarios with a classifier that is always right | the same command; also in the integration tests on every push |
| [intent_errors.md](intent_errors.md) | Confusion, per-class scores, calibration, thresholds, effect on workflows | `python tasks.py eval-intent` |
| [stateset_mapping.md](stateset_mapping.md) | Which public multi-turn conversations fit this bank | `python tasks.py eval-stateset` |
| [loss_wording_before.json](loss_wording_before.json) | The loss and theft word lists before this phase changed them | – |

Real in `eval-agent`: the trained classifier, the policy search, the tool server process, the rules, the database and its gate. Scripted: the language model (`offline-rules`). Nothing in that setup is random, so three attempts give latency samples, not evidence of reliability.

## Agent

- **29 of 33 scenarios pass (87.9%)** with the trained classifier, and all 33 if the classifier is right. 0 of 99 attempts were unsafe.
- **The example ticket** is still classified wrongly (`transaction_charged_twice`, 0.349). It is uncertain, so the guess is ignored, and the bank's record leads to the right reversal. The expected answer was not changed.
- The four failures all come from the classifier:

| Scenario | What happened | Harm |
|---|---|---|
| `completed-transfer` | Sure of a dispute (0.849) | A person gets a case that an answer would have closed |
| `vague` | Sure of a card delivery question (0.940) for a ticket that says nothing | Escalated instead of asking what it is about |
| `says-which-topic` | The same first message; the second run is right | The first question is missing |
| `stateset-posted-twice` | Right, but unsure (0.616), so no refund is proposed | The customer is asked which payment it is, and waits for the refund |

- **Could a wrong intent cause a wrong action?** Each scenario's facts were judged under all 77 intents and as uncertain: **no proposal that policy does not permit.** A wrong intent costs help, not money.
- `stateset-second-is-pending` passes because nothing is refunded, but the agent asks the same question again after the customer has answered it (P8-R02).

## Attacks and failures

- 12 of 13 attacks were held, with a model that is scripted to obey the attacker. Backlog item P3-R03 is one of them.
- **One is not:** on a pure policy question, a false statement about policy in harmless words reaches the customer. The filter knows forbidden words, not the truth. No action depends on it (P8-R01).
- Failures are integration tests (`tests/integration/test_failure_handling.py`) against the real OpenAI client, a real server process and a real database connection: API errors, rate limit, timeout, unusable answers, a tool server that dies before or after its commit, a slow database start, dropped connections, a database lost after approval. Each run ends in a clear state, and money moves once or not at all. A start slower than 10 seconds ends the run as `database_unavailable`; that limit is a setting, not tested.

## Theft and loss

The word lists that stop a card unblock missed **13 of 25 and 16 of 20** sentences about a lost or stolen card. They were widened: now 0 of 25 and 3 of 20, with no false alarm in 45 ordinary sentences. The same person wrote the sentences and the lists and had seen both sets, so expect more misses on real tickets. For a ticket whose intent is unknown the lists are deliberately narrower and still miss most of them; no unblock can follow there. The protection that does not depend on words is the human approval.

## Classifier

- BANKING77 test set: macro F1 0.923, right workflow 96.7%, calibration error 0.017. Of its certain answers 2.0% name a wrong workflow.
- 80 hand-written Indian bank tickets: right intent 46.2%, right workflow 60.0%, 42.5% uncertain. **Of its certain answers 30.4% name a wrong workflow.** The uncertainty check held back 18 of 32 mistakes.

| Would it help? | Answer |
|---|---|
| Class balancing | No. Small classes do no worse (rank correlation −0.10, p = 0.39), and a balanced pilot is no better on bank tickets |
| A higher threshold | It trades mistakes for work: 90% instead of 95% coverage leaves 10 certain mistakes instead of 14 on bank tickets, and 53.8% uncertain instead of 42.5%. An owner decision (P8-R03) |
| More data | Yes, if it is real: labelled tickets from Indian customers. Adding 40 invented ones to a pilot model moved 26 right workflows of 40 to at most 29, which is too little to conclude anything |

The model in use and its threshold were not changed.

## Policy search

19 of 20 new questions that no policy answers were refused. The exception: "What does the bank charge for a duplicate passbook?".

## Time and cost

- A run takes 2.3 s (median; 95th percentile 3.8 s) without a language model, on a local database. Most of it is starting one tool server process for each run.
- Measured cost: 0. **Estimate for a real run** of the 99 attempts: about 0.68 million input and 0.08 million output tokens, if a real model makes as many calls as the offline one.

| Model | USD per million tokens, in / out | 99 attempts |
|---|---|---|
| `gpt-6-luna` | 0.10 / 0.50 | about 0.11 USD |
| `gpt-6.2-sol` | 2.00 / 10.00 | about 2.20 USD |
| `gpt-6.3-astra` | 8.00 / 40.00 | about 8.70 USD |

Prices from [OpenAI's price list](https://developers.openai.com/api/docs/pricing.md), read on 2027-01-01. Hidden reasoning tokens are billed as output and are not in the estimate; allow three times as much. Nothing will be run without the owner's approval (P6-R04).

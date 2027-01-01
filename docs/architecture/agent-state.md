# Agent: stages, rules and recovery

What is implemented (Phase 6). Design: §5 and §6 of the specification; reasons: the [phase 6 plan](../superpowers/plans/2027-01-01-phase6-agent.md) and [decision 0010](../decisions/0010-sync-checkpointer-and-uncertain-tickets.md).

A model is used in two places: `understand` (read the details, and say whether anything suggests a loss) and `investigate` (pick read-only tools). Every decision, write, edge and reply is code ([decision 0013](../decisions/0013-no-model-text-and-stop-only-signals.md)).

## Stages

| Node | Does | On failure |
|---|---|---|
| `understand` | model extracts amount, date, rail, reference, merchant and `possible_loss`; schema-checked | 3 unusable answers: `ask_customer`, or on to `classify` if the general word list reports a loss. Outage: run stops |
| `classify` | intent model. An uncertain guess is not stored as the ticket's intent | no model loaded: run stops |
| `clarify` | uncertain, and nothing names a transaction: ask what it is about. No tools | |
| `retrieve` | checks that the policies the rules cite are current, then searches | run stops |
| `investigate` | model picks read-only tools, at most 6 calls, refused ones included. Code then reads the facts for the ticket's customer | a failed tool is missing evidence. 2 unusable answers end the search |
| `validate` | `rules.validate`: pure, `now` passed in. Links the ticket to the transaction | |
| `escalate` | `create_escalation`, one per reason | run stops |
| `propose` | `propose_refund`; stores `awaiting_proposal_id`; sends the interim reply | refused: `escalate` |
| `wait_for_approval` | `interrupt()` and nothing else | |
| `execute` | `execute_approved_action`. An unblock is held back (`loss_reported`, `customer_wrote_again`) if a loss was reported, or if the customer has written anything in any ticket since the run that proposed it began | no answer: read the proposal's status |
| `ask_customer`, `respond` | the reply, from fixed sentences and bank records | |
| `save` | reply, ticket status and run row in one transaction | run stops |

Order: `understand → classify → (clarify | retrieve → investigate → validate)`, then any of `escalate → propose → wait_for_approval → execute` that apply, then `respond` or `ask_customer`, then `save`. Escalation comes before a proposal, and again after one that was rejected, expired or refused.

State: `agent/state.py`. LangGraph saves it after every step. Only the types in `STATE_TYPES` are rebuilt from a saved checkpoint.

## Uncertain tickets

An uncertain guess never chooses anything: the rules get no intent and no workflow. If the ticket names a transaction, it is investigated and the bank record decides. The only thing it can lead to is a proposal to reverse a failed transfer that was debited, which a person must approve. After we have asked about a card that is still blocked, an uncertain run that names no payment goes to a person. An uncertain guess never leads to a refund or an unblock, and always adds the escalation `low_confidence`.

## Rules

The first matching row wins. "Transaction" workflows are failed_transfer, pending_transfer, refund, duplicate_charge, dispute, and every uncertain ticket.

**First, for every workflow:** if the intent, the subject, the customer's words or the model (`possible_loss`) report loss, theft or fraud, escalate `suspected_fraud`. For the two unblock intents a wider list of words counts (someone else, can't find, not me, dropped, no longer with me). What the lists miss is measured in `reports/phase8/`. An unblock also needs a ticket that mentions a card, PIN or ATM, and the customer's fixed confirmation. Words and models can only block a proposal, never cause one.

**Card problems** (`card_problem`)

| # | Case | Outcome |
|---|---|---|
| 1 | The profile was not seen, or disagrees with the record | escalate `incomplete_evidence` |
| 2 | A card is held for suspected fraud, or (for an unblock) a loss was ever suspected for the customer (by a model, or sent to the fraud team), or another unresolved ticket reports one | escalate `suspected_fraud` |
| 3 | Intent `pin_blocked` or `card_not_working`, and one card is blocked for wrong PIN attempts | closed proposal: escalate; KYC not verified: ask to verify; last message is not the fixed confirmation, or the model did not say "no loss": ask for it once; if it was asked or given before, escalate `incomplete_evidence`. Any other answer since the question, in this or another unresolved ticket, also escalates; otherwise propose `card_unblock` |
| 4 | Same intents, several such cards | ask which card |
| 5 | Same intents, a card blocked for another reason | escalate `incomplete_evidence` |
| 6 | Anything else | policy answer, see below |

**Transactions**

| # | Case | Outcome |
|---|---|---|
| 1 | No detail that identifies a transaction | ask for the details |
| 2 | Duplicate charge: posted, completed CARD debits, same account, merchant and amount, within 10 minutes. Exactly two, neither credited. If the customer names one charge, code looks for its twin | closed proposal: escalate; KYC: ask; otherwise propose `refund` of the later one |
| 3 | Same, three or more | escalate `incomplete_evidence` |
| 4 | No transaction fits the details | escalate `incomplete_evidence` |
| 5 | Several fit | ask which one |
| 6 | Its status was not seen in the investigation, or disagrees with the record | escalate `incomplete_evidence` |
| 7 | Reversed, or already credited | no action |
| 8 | `initiated`, or a CARD payment that failed or is pending (no policy covers these) | escalate `incomplete_evidence` |
| 9 | Failed, no debit posted | no action |
| 10 | Failed, debit posted | closed proposal: escalate; KYC not verified: ask; fewer than 2 business days since first contact: wait, or escalate `transfer_overdue` if the 5 business days have passed; otherwise propose `reversal` |
| 11 | Pending within 24 h (UPI, IMPS) or 2 business days (NEFT) | wait |
| 12 | Pending longer | escalate `transfer_overdue` |
| 13 | Completed, workflow dispute, first raised within 120 days | escalate `dispute_review` |
| 14 | Completed, workflow dispute, later | no action |
| 15 | Completed | no action |

**Policy answer** (`verification`, `other`, card row 6): answer if retrieval is sufficient, otherwise escalate `incomplete_evidence`.

**In addition to any row**, with a matched transaction: 2 or more earlier contacts adds `repeat_contact`; amount of ₹1,00,000 or more adds `high_amount`. An uncertain ticket that reaches validation always adds `low_confidence`.

Three escalation reasons are new: `transfer_overdue`, `suspected_fraud`, `dispute_review`. Filing them under `incomplete_evidence` would record a false reason. Each rule names the policy section it implements, version included. The API checks at startup, and `retrieve` in each run, that those versions are current, so code can never silently apply a superseded rule. Repeat contacts on card problems are not counted: tickets have no link to a card.

## Final status

| Ending | Run | Ticket |
|---|---|---|
| Asked the customer | completed | awaiting_customer |
| Nothing to do, or executed | completed | resolved |
| Waiting period still open | completed | open (never `resolved`: the money is still out) |
| Policy answer, with or without a fixed answer | completed | open |
| Escalated only; proposal rejected, expired or refused | escalated | escalated |
| Any of the first three with an escalation as well | completed | escalated |

## The reply

Every sentence is fixed in `agent/reply.py` or `agent/policy_answers.py`; amounts, dates, shops and card digits come from the bank's records. No text of a model is sent. A policy question (rule `policy_answer`) gets the reviewed answer of the best-ranked section and its citation, if the stored section is still the one that was reviewed. Otherwise the reply says that staff will write. `response_source` is always `template`; runs from before decision 0013 can show `model`.

## Pause, resume, recovery

**A run that has a proposal never becomes `failed`.** An error after `propose` returns it to `awaiting_approval` with a `failure_reason`.

- On resume LangGraph runs the interrupted node again from its first line, so `wait_for_approval` only waits.
- **Claim:** one UPDATE takes a waiting run whose proposal is no longer pending. Two resumes cannot both win.
- **Where it continues:** at the interrupt with the decision, or at the node that failed. Without a checkpoint it stops with `checkpoint_missing`; it never starts afresh.
- **Who resumes:** the decision endpoint, for every run that waits on the proposal; `GET /proposals` and API startup, for runs whose proposal was decided or expired. A run that stopped on an error continues only through `POST /runs/{id}/resume`.
- **Restart:** startup settles the runs left in `running` with `process_restart`: back to waiting if there is a proposal, otherwise `failed`. An advisory lock allows one API process per database.
- Execution is idempotent in the database, so a repeated `execute` returns the first result.

`failure_reason` is one of `model_unavailable`, `classifier_unavailable`, `execution_unconfirmed`, `policy_outdated`, `checkpoint_missing`, `database_unavailable`, `tool_server_failed`, `retrieval_unavailable`, `process_restart`, `internal_error`. Exception text is never stored.

## Clocks

Policy rules use one clock: `RELAYOPS_DEMO_NOW` if set, because the fixture data ends on 20 November 2026, otherwise the real time. Proposal and approval expiry always use the database's clock.

## Records

Each finished or failed step writes an audit event (`node.<name>` or `node.<name>.failed`) with its duration. Each tool call writes a `tool_invocations` row, refused calls included. Tokens and cost add up on `agent_runs`; if no price is configured, the run is marked and its cost reported as unknown.

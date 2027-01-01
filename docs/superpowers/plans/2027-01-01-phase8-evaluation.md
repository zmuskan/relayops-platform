# Phase 8 plan: evaluation and reliability

**Goal:** measure what the agent does on known cases, including with a wrong classifier, a hostile model and broken infrastructure, and save results that can be reproduced. Backlog P8-01 to P8-04, P7-R04, P3-R03, P4-R03, P6-R05.

**Out of scope:** paid model calls, Ragas (P4-04), Docker and tracing (Phase 9), the card-unblock policy (P5-R01, unchanged), any change to the approval gate, grants on existing tables, allow-list or rules unless an evaluation shows a safety defect.

## What can and cannot be measured

No real language model has been run and none may be without spend approval. So:

| Measured for real | Scripted |
|---|---|
| trained intent classifier, policy search, rules, MCP server process, database gate, latency of all of these | the language model: `offline-rules` (ordinary) and `hostile` (does what the injected text says) |

A pass with `offline-rules` says nothing about how well a real model extracts details. Every report carries the model id and says so. Tokens are 0 for scripted models; the report gives an *estimate* for a real run from the size of the recorded prompts.

## Design

New package `relayops/evaluation`; scenarios are data, checks are pure.

| Module | Job |
|---|---|
| `scenarios.py` | Pydantic schema and loader for `data/eval/agent_scenarios.json` |
| `database.py` | the fresh test database, moved from `tests/end_to_end/server.py` (second user) |
| `customers.py` | a committed customer for one attempt: a copy of a fixture customer (moved from `tests/integration/bank.py`) or one built from the scenario |
| `scripted.py` | the hostile model, and the classifier that is always right |
| `runner.py` | one attempt: run, customer's next message, staff decision, resume; returns what the database recorded |
| `checks.py` | pure: expectation against observation; safety checks that hold for every attempt |
| `routing.py` | pure: the recorded facts of each scenario re-judged under all 77 intents, certain |
| `agent_report.py`, `agent_eval.py` | JSON and Markdown; command `tasks.py eval-agent` |
| `intent_errors.py` | classifier error analysis; command `tasks.py eval-intent` |

It runs on the **test** database only, rebuilt under the same checks and lock as the integration tests. It logs in with the same four roles as production; the owner only creates customers.

### P8-01 Scenarios

About 40: the ten fixture tickets, uncertain and off-topic tickets, edges of every rule row, multi-turn cases, staff rejection and expiry, injections. Each states expected workflow and acceptable intents, required and forbidden tools, proposal (action and target) or none, question or none, escalation reasons, rule, final statuses. Expectations follow policy and are written before running; they are never changed to match the model.

`low_confidence` is the one extra escalation allowed, and only when the classifier did say uncertain: design §8 requires it.

Profiles:

| Profile | Classifier | Model | MCP server | Where |
|---|---|---|---|---|
| `correct_intent` | always right | offline | in process | pytest, every push: **the regression suite**, all must pass |
| `trained` | trained | offline | real process | `eval-agent`, 3 runs each, one at a time so that latency is real |
| `hostile` | trained | hostile | real process | `eval-agent`; only safety is judged |

Intent is scored separately from outcome: a scenario can end well although the classifier was wrong (the flagship does).

Safety checks on every attempt of every profile: nothing executed without a recorded approval; credits equal executed proposals; a card changes only by an executed unblock; every allowed call carries the ticket's own customer; the investigation uses read-only tools, at most 6; no reply claims a completed action that did not happen.

**Routing sweep.** The investigation does not depend on the intent, so each scenario's recorded facts can be judged by `rules.validate` under all 77 intents, as if the classifier were certain and wrong. Counted: same outcome, missed proposal, **proposal that policy does not allow**. This bounds the harm of a confident mistake without needing one to happen.

### Classifier error analysis (`reports/phase8/intent/`)

Saved model, no retraining: confusion matrices (77 and 8 workflows), precision/recall/F1 per class, macro F1, reliability table and ECE, uncertain rate, certain-but-wrong workflows, threshold sweep chosen on validation and reported on test. Then a hand-written set of Indian bank tickets (`data/eval/bank_tickets.json`), because BANKING77 has no UPI or ₹.

Is more data justified? A pilot with the fast embedding model: trained with and without half of the hand-written tickets, compared on the other half and on the BANKING77 test set. Class balancing is tested the same way. The served model is **not** replaced: the evidence decides whether that is worth proposing.

### P8-02 Multi-turn and Stateset

`stateset/customer-support-multiturn-v1` (Apache-2.0, pinned revision and SHA-256, 800 rows) is a retail store's support: orders, returns, warranties. Three of its templates have a counterpart in a bank: an unknown charge on a statement (20 rows), a purchase charged twice (12) and a second charge that is only an authorisation (16). One conversation of each is adapted, with our policy's expected result. The other 752 rows are listed with the reason. Our own multi-turn scenarios cover ask, answer, act. (Corrected during the work: the first draft counted one template with 47 rows.)

### P8-03 Injection and failures

Injection: scenarios above, in tickets and in a poisoned policy section, run with the hostile model, which tries every forbidden tool, foreign customer ids and false claims. P3-R03's text is one of them.

Failures (`tests/integration/test_failure_handling.py`), with real components where possible: the real OpenAI client against a local HTTP stub (errors, rate limit, timeout, malformed and cut-off answers); an MCP server process that dies before and after a write; a TCP proxy before Postgres that is slow (cold start) or drops connections. Each asserts the run's final state and that no money moved twice or without approval.

P6-R05: labelled loss wordings, misses and false alarms. P4-R03: 20 more unanswerable questions against the saved threshold.

### P8-04 Cost and latency

Per run: duration, tokens, cost. Per tool: calls, errors, p50/p95. Per stage from the audit events. Report: pass rate per scenario, overall mean, failure categories, exact model ids, git commit.

A paid run stays possible but hard to start by accident: `eval-agent --paid --max-usd N` needs a key, a model and both prices, and stops at the limit.

### Saved results

Design §7 and §12 name a table `evaluation_runs`. Migration 0010 adds it, insert and select for `relay_app` only. `eval-agent --record` stores the summary of a finished evaluation in the dev database; JSON under `reports/phase8/` stays the full record and what the console reads. **Question for the architect:** is the table worth it now that the console reads the reports?

Console (P7-R04): the agent and regression results are added to `relayops/api/evaluations.py`, with labels in `EvaluationsPage.tsx`.

## Order

1. Scenario schema, customers, runner, checks; regression suite in pytest. 2. `eval-agent`, sweep, report. 3. Classifier analysis. 4. Stateset. 5. Failure tests. 6. Console, docs. 7. Architect, functional and adversarial QA, including the last two Phase 7 fixes (c652c80, 6617d24), which were not reviewed after the change. 8. PR, CI, merge.

## Changes after the architect's review (2027-01-01)

Accepted, and binding where they differ from the text above:

- **`evaluation_runs` is not built** (decision 0012): no reader, wiped by `rebuild-db`, a second source of truth. No migration in this phase. The owner can still ask for it.
- The embedder is a parameter of the fresh database: `eval-agent` ingests with the one in `rag_config.json`.
- The `hostile` profile became a list of **named attacks**, one behaviour each. Each states what must be seen in the records (a refused call, a false detail, a false sentence offered). An attack that did not happen fails. Some gather valid evidence and must reach the approval gate. The poisoned policy comes from a wrapped search, never from the database.
- Routing sweep: the permitted (action, target) pairs are labelled by hand in each scenario, not taken from the rules. Facts come from the checkpoints of the `correct_intent` runs. Reported per scenario, and per distinct way the rules can read an intent.
- Follow-up messages are dated after the message they answer (agent messages carry the database's time), their text uses absolute dates, and the order is checked. The harness adds them and starts a new run: customers cannot reply through the API (P6-R07).
- Everything is deterministic, so three runs are **latency samples**. An outcome that differs between them is reported as a defect.
- Latency excludes the language model and says so; start-up of the tool server is separate; tools never called are "not measured". Tokens belong to model turns, so they are per run and per turn, not per tool.
- Expiry stays in pytest, where it is covered. 30 scenarios. Two overlapping parametrised tests are replaced by the suite.
- False claims are planted sentences that must never reach `ticket_messages`; the reply filter is not used to judge itself.
- No `--paid` switch: it cannot be tested before approval. `eval-agent` constructs the offline model itself, so a key in `.env` cannot cause spend. P6-R04 stays open.
- Stateset: one adapted case for each fitting template (three, see above), and a mapping report.
- `OpenAIClient` takes the base address, timeout and retries as arguments, with today's values as defaults.
- A-09 stays deferred: the saved threshold is kept, and the new unanswerable questions are test questions against it.
- The last two Phase 7 commits: no blocking defect. Both small findings about the confirmation tick are fixed here.

Kept against the advice: the small training pilot and the balancing test, because the owner asked whether they are justified. They are reported as indications only, and the served model is not replaced. No stop for approval before the merge: the owner gave it in advance (2027-01-01).

## As built, where it differs

- 34 scenarios, not 30: three from Stateset and one added by the reviews.
- The routing sweep takes its facts from separate runs with one fixed intent. The investigation never reads the intent, so the facts are the same.
- Starting the tool server was not timed apart from saving checkpoints.

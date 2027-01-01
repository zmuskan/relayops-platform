# Phase 6 plan: LangGraph agent, approvals in the API, run records

Sources: design §5 to §8, §11, §12; `docs/architecture/agent-state.md`; `docs/api/contracts.md`; audit A9 to A12. Backlog: P6-01 to P6-04, A-06, A-07, P1-C06, P2-N02, P3-R02, P5-R02, P5-R03. Where this plan changes an earlier document, that document is updated in the same phase.

**In scope:** the 13-node graph, `LLMClient` tool calling and token usage, pure `validate` rules, checkpointer tables, run service (start, pause, resume, recover), API endpoints for tickets, runs and proposals, SLA due dates, the flagship ticket end to end without a paid model.
**Out of scope:** React (7), scenario evaluation and the injection suite (8), OpenTelemetry and Docker (9), `GET /evaluations` (its table arrives in 8), any real-model run (needs spend approval).

## What the installed libraries do (langgraph 1.3.6, checkpoint-postgres 3.3.1)

Checked by reading the source and running a probe:

1. `interrupt()` re-runs its node from the start on resume; earlier nodes do not run again.
2. If a node after the interrupt fails, the resume value is already saved. `ainvoke(None)` continues at the failed node. A second `Command(resume=...)` does **not** replace the saved value.
3. `Command(resume=...)` for an unknown thread silently **starts a new run** with empty state. The service must check that a checkpoint exists first.
4. Default durability is `async`: a step can start before the previous checkpoint is stored. We use `durability="sync"`.
5. Tables: `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations` (10 migrations, three with `CREATE INDEX CONCURRENTLY`, which cannot run in Alembic's transaction). Saving and loading needs SELECT, INSERT and UPDATE. DELETE is used only by prune and delete-thread, which we do not call.
6. By default, loading a checkpoint imports and runs any Python type it names. We pass an explicit list of our own types.
7. `AsyncPostgresSaver` uses async psycopg, which cannot run on Windows' Proactor event loop, and the MCP child process needs exactly that loop. The project is developed on Windows, so we use the sync `PostgresSaver` with its four methods called in a worker thread.

## Decisions

### A. Uncertain tickets (P3-R02, A11)

The classifier suggests a route; bank records decide. An `uncertain` prediction is stored for display and **never read by routing or rules**.

- Uncertain, and the ticket names nothing to look up (an amount, a reference, a merchant, or a date with a rail): `clarify` asks one question. No tools run.
- Uncertain, with something to look up: retrieve policy by the ticket's own words, investigate read-only, then apply the *record-driven* rules only: what the matched transaction's recorded status says. Every one of them also escalates with `low_confidence` (POL-ESCALATION: low confidence on a money issue).
- The only proposal allowed for an uncertain ticket is the reversal of a **failed transfer whose debit is posted**. The record alone proves the bank owes that money. Refunds and card unblocks depend on what the customer meant, so an uncertain ticket never proposes them.
- A proposal is a request. Nothing changes without a human approval, which the database enforces.

The flagship ticket therefore proposes the reversal and escalates with `repeat_contact` and `low_confidence`.

A confident but wrong route is limited the same way: for transfer, refund and dispute workflows a `failed` or `pending` record is handled by the transfer rules, because the policies choose by recorded status.

### B. Two clocks (A9)

Policy rules take `now` from one `clock` passed in. `RELAYOPS_DEMO_NOW` (set to the fixture time in `.env.example`) fixes it; empty means the real clock. Proposal expiry, audit and run times keep the database clock. Holidays are extended to the end of 2027.

### C. `LLMClient` (A10)

`complete_json` returns the object with its token usage. New `choose_tools` takes the conversation so far and returns tool calls. `LLMOutputError` (unusable output: retry makes sense) is split from `LLMError` (the service failed: stop). Temperature is sent only if `RELAYOPS_LLM_TEMPERATURE` is set, because some models reject it. Cost comes from two configured prices; without them the run records `cost_known: false` instead of a made-up zero.

`OfflineModel` is a rule-based stand-in for demos and tests: regex extraction, a fixed order of read-only calls, no free text. Its model id is `offline-rules`, so its runs can never pass for real-model results. Chosen with `RELAYOPS_LLM_PROVIDER=offline`; the default is `openai`.

### D. Who finds the facts

- The model chooses read-only calls. They are the evidence.
- Code then matches the ticket to one of the customer's debits using the extracted details, over all of the customer's accounts, links `tickets.transaction_id`, and reads earlier contacts, first contact, disputes, cards, KYC and closed proposals. Scope is the run's customer, in SQL.
- Evidence is complete only if the investigation itself saw what the decision depends on (the profile, and the target transaction's status) and it agrees with what code reads afterwards. A failed call matters only if the needed fact was never obtained. Otherwise: `incomplete_evidence`, no proposal.
- One match: target. Several: ask the customer. None, although details were given: escalate (POL-ESCALATION). None and no details: ask.

### E. Rules (`agent/rules.py`, pure)

The first matching row wins. "Transaction" workflows are failed_transfer, pending_transfer, refund, duplicate_charge, dispute, and every uncertain ticket.

**First, for every workflow:** if the intent or the customer's words report loss, theft or fraud, escalate `suspected_fraud`. Words can only block a proposal, never cause one.

**Card problems** (`card_problem`)

| # | Case | Outcome |
|---|---|---|
| 1 | The profile was not seen, or disagrees with the record | escalate `incomplete_evidence` |
| 2 | A card is held for suspected fraud | escalate `suspected_fraud` |
| 3 | Intent `pin_blocked` or `card_not_working`, and one card is blocked for wrong PIN attempts | closed proposal: escalate; KYC not verified: ask to verify; otherwise propose `card_unblock` |
| 4 | Same intents, several such cards | ask which card |
| 5 | Same intents, a card blocked for another reason | escalate `incomplete_evidence` |
| 6 | Anything else | policy answer, see below |

**Transactions**

| # | Case | Outcome |
|---|---|---|
| 1 | No detail that identifies a transaction | ask for the details |
| 2 | Duplicate charge: posted, completed CARD debits, same account, merchant and amount, within 10 minutes. Exactly two, neither credited | closed proposal: escalate; KYC: ask; otherwise propose `refund` of the later one |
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

### Final status

| Ending | Run | Ticket |
|---|---|---|
| Asked the customer | completed | awaiting_customer |
| Nothing to do, or executed | completed | resolved |
| Waiting period still open | completed | open (never `resolved`: the money is still out) |
| Escalated only; proposal rejected, expired or refused | escalated | escalated |
| Any of the first three with an escalation as well | completed | escalated |

### F. The reply

Code writes the outcome sentences (what was decided, what was done). The model adds an explanation from the decision's policy sections and the retrieved chunks. The explanation is dropped if a citation does not match a supplied section, if it says money moved or a card works when nothing was executed, if it uses any number that is not in the supplied facts or policies, or if it contains a link, a contact detail, a relative date or a request for a credential. Then, and when the model fails, the code-written reply with its citations is used and `response_source` records it. This changes `agent-state.md` ("model error → failed"): after an execution, a run must not be reported as failed because a paragraph could not be written.

### G. Pause, resume, recovery

**Invariant: a run that has a proposal never becomes `failed`.** Any error after `propose` returns it to `awaiting_approval` with a `failure_reason`. One function (`runs.stop`) applies this to errors and to restarts, and finds the proposal by `awaiting_proposal_id` or by `run_id`, so a crash between the insert and the run update is covered.

- `wait_for_approval` holds only `interrupt()`. The service reads the proposal's status from the database and passes that in; no request body reaches the graph.
- `propose` writes `awaiting_proposal_id` as soon as the tool returns. In the same transaction it sends the customer an interim reply (POL-SLA wants a first response within 4 business hours; a decision can take 24).
- When the graph pauses, one UPDATE sets `awaiting_approval` if the run is `running`. The service then tries to claim it, so a decision made in between is picked up at once.
- **Claim:** one UPDATE that requires `awaiting_approval` **and** a proposal that is no longer pending. Two resumes cannot both win.
- **Resume:** claim, load the checkpoint, then: waiting at the interrupt → `Command(resume=...)`; stopped at another node → `ainvoke(None)`, followed by the pause step if it pauses; no checkpoint → error, never a fresh start.
- **Who wakes runs:** the decision endpoint, for every run waiting on that proposal (P5-R03); `GET /proposals`, and startup, for every waiting run whose proposal is no longer pending, unless it stopped on an error. After an error only `POST /runs/{id}/resume` tries again: nothing retries an execution by itself.
- `execute` after an unknown outcome reads the proposal. Executed: continue with the stored result. Not executed: stop as above; `POST /runs/{id}/resume` tries again. Execution results are read by proposal status first, so an expired approval is recorded as expired.
- Restart: runs left in `running` go through `runs.stop` with `process_restart`.
- `save` is one transaction: reply, ticket status, run row. It does nothing if the run is already finished.
- One API process is assumed. A Postgres advisory lock taken at startup enforces it.

### H. Failures

| Failure | Result |
|---|---|
| Model timeout or outage in `understand` or `investigate` | `failed`, nothing proposed |
| Invalid structured output, 3 attempts | ask the customer for the details |
| MCP server will not start, or dies before a write | `failed`; after a proposal exists, `awaiting_approval` with a reason |
| One tool fails during investigation | incomplete evidence, escalate |
| Database down | as above when it can be written; otherwise the restart rule |
| Classifier not loaded | `failed` (`classifier_unavailable`) |

`failure_reason` is a fixed code, never exception text.

## Files

| Module | Job |
|---|---|
| `database/migrations/versions/0008` | checkpointer tables and grants; three escalation reasons |
| `core/llm.py`, `core/config.py`, `core/calendar.py` | C, B |
| `mcp_server/schemas.py` | the new escalation reasons |
| `core/sla.py` | due dates: 4 business hours (09:00 to 18:00 IST, assumed), 3 business days |
| `agent/state.py` | typed state |
| `agent/rules.py` | matching and `validate`, pure |
| `agent/facts.py` | customer-scoped queries behind D |
| `agent/investigate.py` | the capped tool loop |
| `agent/prompts.py`, `agent/reply.py` | prompts and schemas; reply templates and checks |
| `agent/policies.py` | the policy sections the rules implement, and the check that they are current |
| `agent/graph.py` | nodes and edges |
| `agent/checkpoints.py` | the saver of point 7 |
| `agent/runs.py` | run rows: start, pause, claim, finish, recover |
| `agent/service.py` | drives runs: connects MCP, invokes and resumes the graph |
| `agent/offline_model.py` | C |
| `api/app.py`, `api/cases.py`, `api/main.py` | endpoints |
| `demo/phase6.py` | flagship ticket over the real server, models and database |

## Tests first

- **Unit:** each row of E with its boundaries; uncertain never proposes a refund or unblock; injected text cannot change a decision; reply checks; tool cap, unknown tools, bad arguments; LLM client parsing and leak checks; SLA and calendar; graph routing with fakes.
- **Integration:** checkpoint tables equal what the library's own `setup()` creates, and its migration count is pinned; grants exact; all ten scenarios with the offline model; flagship approve, reject, expire; decision racing the pause; two concurrent resumes; failure after approval then resume executes once; restart sweep; two runs waiting on one proposal; model, tool, server and database failures; API contract.
- **End to end:** flagship through HTTP with the real stdio server.

## Done when

1. P6-01 to P6-04 and the listed carried-over items hold, each with a test or a saved run.
2. `python tasks.py check` passes with the database, and CI passes.
3. `python tasks.py demo-agent` runs the flagship ticket with the real classifier, retrieval and MCP server; output in `reports/phase6/`.
4. The architect and both QA agents have reviewed; findings fixed or filed.
5. Documents, HANDOFF and backlog describe what exists.

## Changed after the architect review

Ordered rule tables with workflows; unblock limited to two intents and blocked by any report of loss; the "never failed with a proposal" invariant; `awaiting_proposal_id` written in `propose`; claim requires a decided proposal; resume depends on where the checkpoint stopped; wake-ups driven from database state; conditions for duplicates, CARD payments and overdue reversals; stricter reply filter; final-status table; interim reply; advisory lock.

The rule that a rejected or expired card unblock bars any later one (P5-R01) is an open policy decision of the owner. This phase applies it unchanged and touches neither the Phase 5 gate nor its triggers.

Three product questions were settled with a reversible default, listed for the owner in `docs/backlog.md`: an interim reply is sent; business hours are 09:00 to 18:00 IST; an uncertain ticket may propose a reversal (never a refund or unblock).

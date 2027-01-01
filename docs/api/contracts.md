# API contracts

All times are ISO-8601 UTC. Money is integer paise. `relay_app` is used for all API operations except the decision endpoint, which uses `relay_approver` (§6.8). Agent runs execute as FastAPI background tasks; starting a run returns immediately.

The exact fields and types of every answer are in the generated schema, [`apps/web/openapi.json`](../../apps/web/openapi.json). A test fails if it is not current; `python tasks.py web-types` renews it and the web app's types. This page says what the fields mean.

## Shared conventions

- All IDs are `int` (Postgres `bigint`) except `run_id`, which is a UUID. `staff_id` is an `int`.
- List endpoints take `limit: int` (1–200, default 50) and `offset: int` (≥ 0, default 0).
- Error bodies are `{"detail": str}` unless a response shape is given below. Validation errors (422) use FastAPI's body without the `input` field.
- Staff identity is selected from the fictional `staff` table in the UI. This is a demo shortcut; there is no real authentication.
- There is no login, so the API answers only to the names `localhost` and `127.0.0.1` (400 for any other `Host`; stops DNS rebinding). A request that changes something and carries the `Origin` of another site gets 403 `{"detail": "cross_site_request"}`. No CORS header is ever sent.
- The web app reaches the API under `/api`; the web server removes that prefix.

## Endpoints

### `GET /health`

Purpose: report DB readiness. Role: `relay_app`.

Request: none.

| Status | Response |
|---|---|
| 200 | `{"status": "ok", "db": "ok", "model": "ok" or "not_loaded"}` |
| 503 | `{"status": "degraded", "db": "unavailable", "model": "ok" or "not_loaded"}` |

`model` reports whether the intent model is loaded. A missing model does not degrade `status`: only the database does.

### `POST /classify`

Purpose: classify text and return calibrated confidence, top alternatives, and uncertainty. Role: `relay_app`.

Request model: `text: str` (required; non-empty after trimming, at most 2,000 characters).

Response `200`: `intent: str`, `workflow: str` (one of the eight agent workflows), `confidence: float` (0.0–1.0), `top3: list[IntentScore]` (at most 3 items), `uncertain: bool`; `IntentScore = {intent: str, confidence: float}`.

| Status | Meaning |
|---|---|
| 200 | Classification returned |
| 422 | Invalid request (missing, non-string, empty after trim, or over 2,000 characters) |
| 503 | `{"detail": "intent model not loaded"}` |

### `GET /system`

Purpose: what this server runs with, so that a screen never presents the demo as more than it is. Role: none (no database).

Response `200`: `policy_now` (the clock of the policy rules and SLA dates, **not** of proposal expiry), `policy_clock_fixed`, `agent_model_id` (null: the agent is off), `offline_stand_in` (fixed rules instead of a language model), `classifier_loaded`.

### `GET /staff`

Purpose: the fictional staff for the demo picker. Role: `relay_app`. Choosing one is not a login.

### `GET /tickets`

Purpose: the ticket queue. Role: `relay_app`.

Query: `status`, `priority` (`high`, `medium`, `unassessed`, `normal`), `workflow`, `classification` (`classified`, `uncertain`, `unclassified`), `assigned_to` (staff id) or `unassigned=true`, `q` (up to 100 characters: ticket code, subject, customer name or code; taken literally), `sort` (`newest` by default, `oldest`, `priority`; the console asks for `priority`), `limit`, `offset`.

Response `200`: `tickets: list[TicketSummary]`, `total` (all matches, not only this page).

- **Intent.** `classification = "uncertain"` means the classifier's confidence was too low. Then `intent` and `workflow` are null and only the confidence is given: a guess is never an intent.
- **Priority** is derived, not stored, and nothing acts on it. First match wins; null for a resolved ticket.

| Priority | `priority_reason` | Fact |
|---|---|---|
| high | `suspected_fraud` | An escalation for suspected loss, theft or fraud |
| high | `high_amount` | An escalation for ₹1,00,000 or more |
| medium | `awaiting_approval` | A proposal waits for a decision |
| medium | `escalated` | The ticket is with a person |
| unassessed | `not_assessed` | No investigation has finished |
| normal | `nothing_flagged` | Investigated, nothing above applies |

| Status | Meaning |
|---|---|
| 200 | Queue returned |
| 422 | Invalid query |

### `GET /tickets/{id}`

Purpose: one ticket with its messages, its runs (newest first) and its escalations. Role: `relay_app`. 404 if it does not exist.

### `GET /tickets/{id}/customer`

Purpose: the records of this ticket's customer: accounts with derived balances, cards, the latest transactions, and other tickets. Role: `relay_app`. The customer comes from the ticket row; the caller cannot name one. Account numbers are masked; e-mail address and phone number are left out.

### `PUT /tickets/{id}/assignment`

Purpose: say who looks after a ticket. Role: `relay_app`. Information for people only: no rule, tool or approval reads it.

Request: `staff_id: int | null` (null releases the ticket), `changed_by: int` (from the demo picker). Both must be JSON integers.

Response `200`: the `TicketSummary`. The change and an audit event (`ticket.assigned`, with old and new person and who changed it) are written in one transaction. 404 for an unknown ticket or staff member; nothing is written then.

### `GET /policies/{source_id}/versions/{version}`

Purpose: the text of one policy version by section, for citations. Role: `relay_app`. `superseded_by_version` is set if a newer version replaced it. 404 if unknown.

### `POST /tickets/{id}/runs`

Purpose: start an agent run as a background task. Role: `relay_app`.

Path: `id: int`. Request: no body.

Response `202`: `{run_id: UUID, status: "running"}`.

| Status | Meaning |
|---|---|
| 202 | Run accepted and started in background |
| 404 | Ticket not found |
| 409 | The ticket already has a run in `running` or `awaiting_approval` |
| 422 | Invalid path |
| 503 | No language model is configured |

### `GET /runs/{run_id}`

Purpose: poll run state, timeline (steps, tool calls, chunks), and response. Role: `relay_app`.

Path: `run_id: UUID`. Request body: none.

Response `200`: `run_id: UUID`, `status: Literal["running", "awaiting_approval", "completed", "escalated", "failed"]`, `timeline: list[TimelineEvent]`, `response: str | None` (null until available), `proposal_id: int | None`, `citations: list[Citation]`, `failure_reason: str | None` (a code from `agent-state.md`), `ticket_id: int`, `model_id: str | None`, `started_at: datetime`, `finished_at: datetime | None`, `input_tokens: int`, `output_tokens: int`, `cost_usd_micros: int`, `cost_known: bool` (false if tokens were used while no price was configured).
- `TimelineEvent = {kind, at, detail}`, where `kind` is `node` (a finished or failed step), `tool` (`ToolCallDetail`), `chunk` (a policy section the search returned) or `approval`. A step is recorded when it ends. A call names its step in `stage`: use that, not the order, because calls carry the server's clock and steps the database's.
- A decision the database refused is in the audit trail (`proposal.decision_refused`), not in the timeline.
- `Citation = {source_id: str, version: int, section: str}`

| Status | Meaning |
|---|---|
| 200 | Run found |
| 404 | Run not found |
| 422 | Invalid path |

### `POST /runs/{run_id}/resume`

Purpose: retry resuming a run whose approval is recorded but whose resume failed. Resume work runs in the background. Role: `relay_app`.

Path: `run_id: UUID`. Request body: none.

Response `202`: `{run_id: UUID, status: str}`.

| Status | Meaning |
|---|---|
| 202 | Resume retry accepted |
| 404 | Run not found |
| 409 | Run status is not `awaiting_approval`, or its proposal is still pending |
| 422 | Invalid path |
| 503 | No language model is configured |

### `GET /runs`

Purpose: run history, newest first. Role: `relay_app`. Query: `status`, `since` (with a time zone), `limit`, `offset`.

Response `200`: `runs`, `total`. `step_ms` adds up the recorded steps, so it leaves out the wait for a decision and the start of the tool server; null if no step was recorded. `cost_known` is false if tokens were used while no price was configured.

### `GET /operations/summary`

Purpose: totals over recorded runs, optionally those started since `since`. Role: `relay_app`.

Response `200`: runs by status, failure and day (India time), `step_time` and `decision_wait`, calls per tool (`refused` by the allow-list and `failed` apart), steps, models with tokens and cost (`unpriced_runs` are not in the sum), proposals by status and escalations by reason. A `Timing` has `samples`; its percentiles are null without samples, never 0.

### `GET /proposals`

Purpose: return the approval queue. Role: `relay_app`. With an agent configured, calls `expire_proposals()` first and then resumes, in the background, the waiting runs whose proposal was decided or expired (see `agent-state.md`).

Query: `status`: a proposal status (`erd.md`) or `decided` for everything no longer pending; default `pending_approval`. `limit`, `offset`. Pending proposals come oldest first because they expire; all others newest first.

Response `200`: `proposals`, `total`. Each has its ticket, customer, amount, status, times, and `decided_by` and `decided_at` if a person decided. `needs_supervisor` is a hint for the screen; the database enforces the limit.

| Status | Meaning |
|---|---|
| 200 | Queue returned |
| 422 | Invalid query |

### `GET /proposals/{id}`

Purpose: what an approver must see. Role: `relay_app`. Reading has no side effect.

Response `200`: `proposal`, `kyc_status`, the `transaction` or `card` **as it is now in the bank's records**, `decision`, `execution_result`, and `runs`: every run tied to this proposal with its `ticket_id`. A second ticket about the same transaction waits on the same proposal, so an approver should read all of these tickets. 404 if unknown.

### `POST /proposals/{id}/decision`

Purpose: record a human decision, then resume the run in the background. Role: `relay_approver`. The endpoint calls the `record_decision()` DB function, which reads the proposal and staff, inserts the approval and an audit event in one locked transaction.

Path: `id: int`.

Request model: `staff_id: int` (required), `decision: Literal["approve", "reject"]` (required), `note: str | None` (optional). The `staff_id` comes from the demo staff picker; it is not authenticated identity.

Response `200`: `{proposal_id: int, status: str, run_resume: "scheduled"}` where `status` is the new proposal status (`approved` or `rejected`).

| Status | Meaning |
|---|---|
| 200 | Decision committed; run resume scheduled in background |
| 404 | Proposal or staff not found |
| 409 | Proposal is not `pending_approval`; no second decision is recorded |
| 409 | `{"detail": "proposal_expired"}` when the proposal is past `expires_at`; waiting runs are resumed as expired |
| 403 | `{"detail": "needs_supervisor"}`; nothing is recorded, the proposal stays pending, no run is resumed |
| 409 | `{"detail": <reason>}` for an approval that could not be executed (`hash_mismatch`, `kyc_not_verified`, `target_mismatch`, `account_closed`, `not_unblockable`, `already_reversed`); nothing is recorded, the proposal can still be rejected |
| 422 | Invalid request |
| 503 | No language model is configured; nothing is recorded |

### `GET /evaluations`

Purpose: the saved evaluation results. Role: none (reads JSON reports in the repository, no database; decision 0012).

Response `200`: `evaluations: list[EvaluationRun]`, from a fixed list of reports in `relayops/api/evaluations.py`. `kind` is `intent`, `retrieval`, `rag_answer`, `agent` or `regression`; `rag_answer` has no results yet. `provenance` is `original` (the only run), `historical` (a first run that was repeated later), `reproduced` or `retrained`. `finished_at` is null if the report has no date. `facts` and the `metrics` of each configuration are the report's own numbers; only the ticket counts are added up here. `selected` is the configuration that this report chose. `notes` are its caveats.

A missing or malformed report is an error (500), never an empty list.

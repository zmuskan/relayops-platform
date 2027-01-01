# API contracts

All times are ISO-8601 UTC. Money is integer paise. `relay_app` is used for all API operations except the decision endpoint, which uses `relay_approver` (§6.8). Agent runs execute as FastAPI background tasks; starting a run returns immediately.

## Shared conventions

- All IDs are `int` (Postgres `bigint`) except `run_id`, which is a UUID. `staff_id` is an `int`.
- List endpoints take `limit: int` (1–200, default 50) and `offset: int` (≥ 0, default 0).
- Error bodies are `{"detail": str}` unless a response shape is given below. Validation errors (422) use FastAPI's body without the `input` field.
- Staff identity is selected from the fictional `staff` table in the UI. This is a demo shortcut; there is no real authentication. Before the UI exists, decisions are made through `/docs`.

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

### `GET /tickets`

Purpose: list the ticket queue, filterable by status. Role: `relay_app`.

Query: `status: Literal["open","investigating","awaiting_approval","awaiting_customer","escalated","resolved"] | None` (the ticket statuses in `erd.md`); `limit`, `offset` as in the shared conventions.

Response `200`: `tickets: list[TicketSummary]`; `TicketSummary = {id: int, ticket_code: str, customer_id: int, status: str, subject: str, opened_at: datetime}`.

| Status | Meaning |
|---|---|
| 200 | Queue returned |
| 422 | Invalid query |

### `GET /tickets/{id}`

Purpose: return a ticket, its messages, and runs. Role: `relay_app`.

Path: `id: int`. Request body: none.

Response `200`: `ticket: Ticket`, `messages: list[TicketMessage]`, `runs: list[RunSummary]`.
- `Ticket = {id: int, ticket_code: str, customer_id: int, status: str, subject: str, opened_at: datetime}`
- `TicketMessage = {id: int, sender: str, body: str, sent_at: datetime}`
- `RunSummary = {run_id: UUID, status: str}`

| Status | Meaning |
|---|---|
| 200 | Ticket found |
| 404 | Ticket not found |
| 422 | Invalid path |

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
- `TimelineEvent = {kind: "node" | "tool" | "chunk" | "approval", at: datetime, detail: dict[str, Any]}`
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

### `GET /proposals?status=pending_approval`

Purpose: return the approval queue. Role: `relay_app`. With an agent configured, calls `expire_proposals()` first and then resumes, in the background, the waiting runs whose proposal was decided or expired (see `agent-state.md`).

Query: `status: Literal["pending_approval","approved","rejected","expired","executed"] = "pending_approval"` (the proposal statuses in `erd.md`); `limit`, `offset` as in the shared conventions. Request body: none.

Response `200`: `proposals: list[Proposal]`; `Proposal = {id: int, run_id: UUID, ticket_id: int, action_type: str, transaction_id: int | None, card_id: int | None, amount_paise: int | None, status: str, created_at: datetime, expires_at: datetime}`.

| Status | Meaning |
|---|---|
| 200 | Queue returned |
| 422 | Invalid query |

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

### `GET /evaluations` (Phase 8, not implemented)

Purpose: list saved evaluation runs. Role: `relay_app`.

Query: `kind: Literal["intent","retrieval","rag_answer","agent","regression"] | None`; `limit`, `offset` as in the shared conventions.

Response `200`: `evaluations: list[EvaluationRun]`; `EvaluationRun = {id: int, kind: str, model_id: str | None, metrics: dict[str, Any], report_path: str, git_commit: str, started_at: datetime, finished_at: datetime}`.

| Status | Meaning |
|---|---|
| 200 | Saved runs returned |
| 422 | Invalid query |

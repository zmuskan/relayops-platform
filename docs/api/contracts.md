# API contracts

All times are ISO-8601 UTC. Money is integer paise. Fields and constraints not stated by the design are marked **[DRAFT CHOICE: …]** for lead review. `relay_app` is used for all API operations except the decision endpoint, which uses `relay_approver` (§6.8). Agent runs execute as FastAPI background tasks; starting a run returns immediately.

## Shared conventions

- **[DRAFT CHOICE: IDs are UUID strings; page limits are positive integers.]** The design does not specify identifier or pagination formats.
- **[DRAFT CHOICE: Error bodies use `{"detail": string}` unless a response shape is given below.]**
- Staff identity is selected from the fictional `staff` table in the UI. This is a demo shortcut; there is no real authentication. Before the UI exists, decisions are made through `/docs`.

## Endpoints

### `GET /health`

Purpose: report DB and model readiness. Role: `relay_app`.

Request: none.

| Status | Response |
|---|---|
| 200 | `{"status": "ok", "db": "ok"}` |
| 503 | `{"status": "degraded", "db": "unavailable"}` |

**[DRAFT CHOICE: Model readiness is not represented in the response because the design specifies only these two bodies.]**

### `POST /classify`

Purpose: classify text and return calibrated confidence, top alternatives, and uncertainty. Role: `relay_app`.

Request model: `text: str` (required; **[DRAFT CHOICE: non-empty after trimming]**).

Response `200`: `intent: str`, `confidence: float`, `top3: list[IntentScore]`, `uncertain: bool`; `IntentScore = {intent: str, confidence: float}`. **[DRAFT CHOICE: numeric confidence range is 0.0–1.0 and `top3` contains up to three entries.]**

| Status | Meaning |
|---|---|
| 200 | Classification returned |
| 422 | Invalid request (**[DRAFT CHOICE: standard FastAPI validation body]**) |

### `GET /tickets`

Purpose: list the ticket queue, filterable by status. Role: `relay_app`.

Query: `status: str | None` (optional; **[DRAFT CHOICE: must be a known ticket status]**); **[DRAFT CHOICE: `limit: int = 50`, `offset: int = 0` pagination]**.

Response `200`: `tickets: list[TicketSummary]`; **[DRAFT CHOICE: `TicketSummary = {id: UUID, status: str, subject: str, customer_id: UUID, created_at: datetime}`; response envelope chosen because design gives no fields.]**

| Status | Meaning |
|---|---|
| 200 | Queue returned |
| 422 | Invalid query (**[DRAFT CHOICE: standard FastAPI validation body]**) |

### `GET /tickets/{id}`

Purpose: return a ticket, its messages, and runs. Role: `relay_app`.

Path: `id: UUID` (**[DRAFT CHOICE: identifier format]**). Request body: none.

Response `200`: `ticket: Ticket`, `messages: list[TicketMessage]`, `runs: list[RunSummary]`. **[DRAFT CHOICE: `Ticket = {id: UUID, customer_id: UUID, status: str, subject: str, created_at: datetime}`; `TicketMessage = {id: UUID, role: str, content: str, created_at: datetime}`; `RunSummary = {run_id: UUID, status: str}`. Design does not specify these fields.]**

| Status | Meaning |
|---|---|
| 200 | Ticket found |
| 404 | Ticket not found |
| 422 | Invalid path (**[DRAFT CHOICE: standard FastAPI validation body]**) |

### `POST /tickets/{id}/runs`

Purpose: start an agent run as a background task. Role: `relay_app`.

Path: `id: UUID` (**[DRAFT CHOICE: identifier format]**). Request: **[DRAFT CHOICE: no body; design specifies no request fields]**.

Response `202`: `{run_id: UUID, status: Literal["running"]}` (**[DRAFT CHOICE: 202 and initial `running` status; design says immediate response but omits status code/value]**).

| Status | Meaning |
|---|---|
| 202 | Run accepted and started in background (**[DRAFT CHOICE: status code]**) |
| 404 | Ticket not found (**[DRAFT CHOICE: missing-ticket behavior]**) |
| 422 | Invalid path (**[DRAFT CHOICE: standard FastAPI validation body]**) |

### `GET /runs/{run_id}`

Purpose: poll run state, timeline (steps, tool calls, chunks), and response. Role: `relay_app`.

Path: `run_id: UUID` (**[DRAFT CHOICE: identifier format]**). Request body: none.

Response `200`: `run_id: UUID`, `status: Literal["running", "awaiting_approval", "completed", "escalated", "failed"]`, `timeline: list[TimelineEvent]`, `response: str | None`. **[DRAFT CHOICE: TimelineEvent fields `{type: str, timestamp: datetime, detail: dict[str, Any]}`; response nullable until available.]**

| Status | Meaning |
|---|---|
| 200 | Run found |
| 404 | Run not found |
| 422 | Invalid path (**[DRAFT CHOICE: standard FastAPI validation body]**) |

### `POST /runs/{run_id}/resume`

Purpose: retry resuming a run whose approval is recorded but whose resume failed. Resume work runs in the background. Role: `relay_app`.

Path: `run_id: UUID` (**[DRAFT CHOICE: identifier format]**). Request body: none (**[DRAFT CHOICE: no fields are described by the design]**).

Response `202`: `{run_id: UUID, status: str}` (**[DRAFT CHOICE: 202 accepted and response shape; exact status value unspecified]**).

| Status | Meaning |
|---|---|
| 202 | Resume retry accepted (**[DRAFT CHOICE: status code]**) |
| 404 | Run not found (**[DRAFT CHOICE: missing-run behavior]**) |
| 409 | Run has no recorded approval needing resume (**[DRAFT CHOICE: conflict condition]**) |
| 422 | Invalid path (**[DRAFT CHOICE: standard FastAPI validation body]**) |

### `GET /proposals?status=pending_approval`

Purpose: return the approval queue. Role: `relay_app`.

Query: `status: str = "pending_approval"` (**[DRAFT CHOICE: optional filter default as shown; accepted values unspecified]**). Request body: none.

Response `200`: `proposals: list[Proposal]`. **[DRAFT CHOICE: `Proposal = {id: UUID, transaction_id: UUID, action_type: str, amount_paise: int, status: str, created_at: datetime, expires_at: datetime}`; schema details are not specified.]**

| Status | Meaning |
|---|---|
| 200 | Queue returned |
| 422 | Invalid query (**[DRAFT CHOICE: standard FastAPI validation body]**) |

### `POST /proposals/{id}/decision`

Purpose: record a human decision, then resume the run in the background. Role: `relay_approver` (reads proposal/staff and inserts approval plus audit event in the same transaction).

Path: `id: UUID` (**[DRAFT CHOICE: identifier format]**).

Request model: `staff_id: UUID` (required), `decision: Literal["approve", "reject"]` (required), `note: str | None` (optional). The `staff_id` comes from the demo staff picker; it is not authenticated identity.

Response `200`: `{proposal_id: UUID, decision: Literal["approve", "reject"], run_resume: str}`. **[DRAFT CHOICE: response fields and `run_resume` value; design does not define the body.]**

| Status | Meaning |
|---|---|
| 200 | Decision committed; run resume scheduled in background |
| 404 | Proposal or staff not found (**[DRAFT CHOICE: staff behavior]**) |
| 409 | Proposal already decided; no second decision is recorded (**[DRAFT CHOICE: exact conflict status/body]**) |
| 422 | Invalid request |

### `GET /evaluations`

Purpose: list saved evaluation runs. Role: `relay_app`.

Request: **[DRAFT CHOICE: no filters or pagination; design gives none]**.

Response `200`: `evaluations: list[EvaluationRun]`. **[DRAFT CHOICE: `EvaluationRun = {id: UUID, created_at: datetime, status: str}`; design does not specify fields.]**

| Status | Meaning |
|---|---|
| 200 | Saved runs returned |
| 422 | Invalid query (**[DRAFT CHOICE: standard FastAPI validation body]**) |

# Agent state model (LangGraph)

Source of truth: design §5 (approach B, pause/resume and failure rules) and §6. Implemented in Phase 6. LangGraph API details (state reducers, `interrupt`, Postgres checkpointer) are verified against the installed version at that point; this document fixes *what* the state holds and what each node may do.

## State

```python
class Evidence(BaseModel):
    tool: str                       # e.g. "get_transfer_details"
    arguments: dict[str, Any]       # model-supplied arguments only (customer_id is injected)
    result: dict[str, Any] | None   # tool output; None if the call failed
    error: str | None

class Citation(BaseModel):
    source_id: str                  # e.g. "POL-FAILED-TRANSFER"
    version: int
    section: str

EscalationReason = Literal["repeat_contact", "high_amount", "incomplete_evidence", "low_confidence", "rejected_proposal", "expired_proposal", "action_refused"]  # same list as erd.md `escalations.reason`


class ExtractedFields(BaseModel):   # output of `understand`, schema-validated
    amount_paise: int | None
    transfer_date: date | None
    rail: Literal["UPI", "IMPS", "NEFT", "CARD"] | None
    reference: str | None
    prior_contacts_mentioned: int | None  # display only; never used by `validate`

class RunState(TypedDict):
    run_id: UUID
    ticket_id: int
    customer_id: int                # from the ticket row; never from model output
    messages: list[TicketMessage]   # full ticket history, oldest first
    fields: ExtractedFields | None
    intent: str | None              # BANKING77 label
    workflow: str | None            # one of the 8 workflows
    intent_confidence: float | None
    uncertain: bool
    policy_chunks: list[RetrievedChunk]
    evidence: list[Evidence]
    tool_calls_used: int            # cap: 6 in investigate
    evidence_complete: bool
    decision: Decision | None       # output of validate (pure rules)
    proposal_id: int | None
    escalation_ids: list[int]
    approval: Literal["approved", "rejected", "expired"] | None
    response: str | None            # final customer-facing reply
    citations: list[Citation]
    status: Literal["running", "awaiting_approval", "completed", "escalated", "failed"]
    failure_reason: str | None
```

`Decision` is the result of the pure rules in `validate`:

```python
class Decision(BaseModel):
    outcome: Literal["no_action", "ask_customer", "propose", "escalate_only"]
    action_type: Literal["reversal", "refund", "card_unblock"] | None
    target_transaction_id: int | None
    target_card_id: int | None
    escalate: bool
    escalation_reasons: list[EscalationReason]
    missing_information: list[str]
    policy_basis: list[Citation]
```

`validate` takes `RunState` facts plus `now` and returns a `Decision`; no I/O, no model call. It is the most heavily unit-tested function in the project.

Facts for `validate`:
- Code (not the model) fetches the ticket history and links `tickets.transaction_id` before `validate` runs. The prior-contact count and the first-contact date come from those DB rows, never from `ExtractedFields.prior_contacts_mentioned`.
- If a fact `validate` needs is missing from the evidence, `evidence_complete = False` and the run escalates (reason `incomplete_evidence`).
- Rejected or expired proposals are never re-proposed automatically. `validate` returns `escalate_only` (reason `rejected_proposal` or `expired_proposal`) if any rejected or expired proposal exists for the same target and `action_type`.

## Nodes

| Node | Reads | Writes | Side effects | Tools allowed | On failure |
|---|---|---|---|---|---|
| `understand` | messages | fields | model call (structured output) | none | schema validation fails after 2 retries (3 attempts total) → `ask_customer` path |
| `classify` | messages | intent, workflow, intent_confidence, uncertain | ML service call | none | service down → `failed` |
| `clarify` | intent, uncertain | response, status | none | none | — |
| `retrieve` | workflow, fields | policy_chunks | RAG query (`relay_readonly`) | none | no evidence → flag, continue; `respond` says so |
| `investigate` | fields, policy_chunks | evidence, tool_calls_used, evidence_complete | model chooses tools; each call logged | investigate list (read-only) | cap reached or tool error → `evidence_complete = False`, go to `validate` |
| `validate` | everything above, `now` | decision | **none (pure)** | none | — |
| `propose` | decision | proposal_id | `propose_refund` inserts a proposal from DB facts; **ends** | `propose_refund` | duplicate → reuse existing proposal; `status: "refused"` → `escalate` |
| `escalate` | decision, approval | escalation_ids | `create_escalation` | `create_escalation` | — |
| `wait_for_approval` | proposal_id | approval, status | `interrupt()` only — nothing else in this node | none | expired → `escalate` |
| `execute` | proposal_id | proposal result | calls `execute_approved_action(proposal_id)` | `execute_approved_action` | refused → `escalate` (`action_refused`, or `expired_proposal`); timeout, closed connection or invalid result → read proposal status, never blind-retry |
| `ask_customer` | decision.missing_information | response, status | none | none | — |
| `respond` | evidence, decision, citations | response, citations | model call (grounded answer) | none | model error after retries → `failed` |
| `save` | state | — | final `agent_runs` row + audit event | none | — |

Edges (design §5 diagram): `understand → classify → (clarify | retrieve) → investigate → validate → {ask_customer | respond | escalate | escalate → propose | propose}`; `propose → wait_for_approval → (execute | escalate) → respond → save`. When a run both escalates and proposes, the order is escalate → propose → wait_for_approval.

## Pause and resume

- **Resume re-runs the interrupted node from its start** (verify in installed LangGraph). Therefore `wait_for_approval` contains only `interrupt()`; inserts live in `propose`, execution in `execute`.
- The approval endpoint commits the approval, then resumes the run in a background task. If the resume fails, `POST /runs/{id}/resume` retries it.
- `execute` is idempotent: an already executed proposal returns its stored result.
- Expiry wake-up: on API startup and on `GET /proposals`, call `expire_proposals()` and resume each affected run with `approval = "expired"`.
- On API startup, runs left in `running` are marked `failed` with `failure_reason = 'process_restart'`.

### What Phase 5 provides for this

- `propose_refund` may return a proposal that an earlier run made. Store its id in `agent_runs.awaiting_proposal_id`; a decision or an expiry resumes every run waiting on that proposal, not only the run that created it. `expire_proposals()` returns the creating run, so join on `awaiting_proposal_id`.
- `record_decision` can refuse without recording anything (for example `needs_supervisor`). Resume runs only on `ok` or `proposal_expired`.
- `relayops.agent.tool_gateway.ToolGateway` is the client wrapper. It does not count calls: the cap of 6 belongs to the graph.
- Each run needs an `agent_runs` row before its first tool call, because the gateway reads the customer from it.

## Recording

Every node appends an audit event (`actor = 'agent'`, `event_type = 'node.<name>'`, `run_id`). Every tool call writes a `tool_invocations` row (including refused calls with `allowed = false`). The MCP client wrapper, running as `relay_app`, is the only writer of that table. Token counts, cost and duration accumulate on `agent_runs` (design §12 Observability).

# MCP tools, resources, and prompts

Implemented in Phase 5: server in `services/relayops/mcp_server/`, client gateway in `services/relayops/agent/tool_gateway.py`. Exact field types are the Pydantic models in `mcp_server/schemas.py`.

Transport is stdio; the agent starts the server as a local child process, connected as `relay_tools`. That URL is the only database credential in its environment. Model-selected calls are permitted only during `investigate`; the cap of 6 calls belongs to the Phase 6 graph. The gateway reads customer and ticket from the run's database row and injects them. A call that names `customer_id`, `ticket_id` or `run_id` itself is refused.

Times are timezone-aware UTC; money is integer paise.

## Tools

All IDs are `int` (Postgres `bigint`, see `erd.md`) except `run_id`, which is a UUID. "Injected" fields are added by the gateway and hidden from the model's view of the schema.

| Tool | Stage; caller | Model-supplied input | Injected | Output |
|---|---|---|---|---|
| `get_customer_profile` | investigate; model | *(none)* | `customer_id` | `{found, profile: {customer_code, full_name, kyc_status, accounts: [{account_id, masked_account_number, status}], cards: [{card_id, last4, status, blocked_reason}]}}` |
| `get_account_summary` | investigate; model | `{account_id}` | `customer_id` | `{found, account: {account_id, masked_account_number, account_type, status, balance_paise}}` |
| `get_transaction_history` | investigate; model | `{account_id, since: date \| None, limit: 1–50 = 20}` | `customer_id` | `{found, transactions: [{transaction_id, direction, amount_paise, rail, status, merchant, posted_at, created_at}]}` |
| `get_transaction_status` | investigate; model | `{transaction_id}` | `customer_id` | `{found, transaction: {transaction_id, status, amount_paise, posted_at, updated_at, reversed_by_transaction_id}}` |
| `get_transfer_details` | investigate; model | `{transaction_id}` *or* `{reference}` | `customer_id` | `{found, transfer: {transaction_id, rail, reference, counterparty, direction, amount_paise, status, posted_at, created_at, updated_at, reversed_by_transaction_id}}` |
| `get_ticket_history` | investigate; model | *(none)* | `customer_id`, `ticket_id` (excluded from results) | `{tickets: [{ticket_code, status, subject, opened_at, workflow}]}` |
| `search_knowledge_base` | investigate; model | `{query: 1–500 chars}` | *(none: policies are not customer data)* | `{sufficient, chunks: [{source_id, version, section, content, score}]}`, current versions only. `sufficient: false` means the policies do not cover the query |
| `propose_refund` | propose; agent code | `{action_type: "reversal" \| "refund" \| "card_unblock", transaction_id \| card_id}` (one target matching the action) | `run_id` | `{status, reason, proposal_id, run_id, existing, amount_paise}` |
| `create_escalation` | propose, escalate; agent code | `{reason}`: an `erd.md` escalation reason | `run_id` | `{escalation_id, existing}` |
| `execute_approved_action` | execute; agent code after resume | `{proposal_id}` | `run_id` | `{proposal_id, status, reason, execution_result}`. Only `ok` and `already_executed` mean the action took effect |

- **Not found.** `found: false` covers both a missing record and another customer's record, so ownership is not leaked.
- **Proposals.** Ticket, customer, amount and account follow from the run and the target row; the caller cannot supply them. A target that may not be acted on gives `status: "refused"` with a reason (`docs/security/permissions.md`) and creates nothing. An open or executed proposal for the same target is returned with `existing: true` and the `run_id` that made it. A finished run cannot propose.
- **Escalations.** One per run and reason; repeating the call returns the first.
- **Unknown outcome.** After `timeout`, `connection_closed`, `invalid_result` or "call not audited; outcome unknown", a write may have been committed. Read the proposal's status before doing anything else.
- **Models.** The server never downloads models: a download once blocked a call. Run `python tasks.py rag-models` first; without them only `search_knowledge_base` fails, with a clear error. `relayops.rag.factory` builds the retriever from `rag_config.json` and refuses a different embedder.
- **Statement timeout.** 10 s in the server; the gateway waits 60 s per call.

### Execute function checks

Exact order and effects: `docs/security/permissions.md` ("execute_approved_action — checks in order"). That document is authoritative.

### Tool call audit

Two independent records:

1. **Gateway, `tool_invocations`:** every agent call, refused and cancelled ones included, with stage, input, output, error and duration. Only `relay_app` can write it.
2. **Server, `audit_events`:** every tool call, resource read and prompt, whoever the client is (Inspector included), unknown tools and malformed arguments too. If the row cannot be written, the caller gets an error instead of the data.

Oversized or deeply nested arguments are cut before logging.

## MCP resources

The agent never reads MCP resources; they exist for MCP Inspector and human use.

| Resource name | URI | Content |
|---|---|---|
| `customer_case_summary` | `relayops://customers/{customer_id}/case-summary` | `customer_id: int`; payload = the `profile` object of `get_customer_profile` |
| `policy_document` | `relayops://policies/{source_id}/{version}` | Policy document text with source ID and version (explicit version, consistent with cited policy identifiers) |
| `account_context` | `relayops://customers/{customer_id}/accounts/{account_id}` | `customer_id: int`, `account_id: int`; payload = the `account` object of `get_account_summary` |

The stdio server has no authentication: anyone who launches it locally can read any customer's resources. This is accepted for a local demo and is also listed under the demo shortcuts in `docs/security/permissions.md`.

The embedding and reranker models load in both the agent process (`retrieve`) and the MCP server (`search_knowledge_base`). This costs memory; the server loads them on the first search only.

## MCP prompts

| Prompt name | Arguments |
|---|---|
| `investigation_template` | `{ticket_id: int}`. The server loads the ticket text and wraps it in delimiters as untrusted data. The customer ID is wrapper context and is never a model-supplied tool argument. |
| `escalation_template` | `{reason: EscalationReason, evidence_summary: str (max 2,000 chars)}`; `EscalationReason` is the list in `erd.md` |

## Per-stage allow-list (design §5)

| Stage | Allowed tools | Resources |
|---|---|---|
| investigate | `get_customer_profile`, `get_account_summary`, `get_transaction_history`, `get_transaction_status`, `get_transfer_details`, `get_ticket_history`, `search_knowledge_base` | none |
| propose | `propose_refund`, `create_escalation` (called by code, not the model) | none |
| escalate | `create_escalation` (called by code) | none |
| execute | `execute_approved_action` (called by code, only after approval resumes the graph) | none |
| all others | none | none |

## Try it

```text
python tasks.py rag-models      # once
python tasks.py demo-approval   # propose, refuse, approve, execute, replay
npx @modelcontextprotocol/inspector python tasks.py mcp-server
```

Saved runs: `reports/phase5/demo.txt` and `reports/phase5/mcp_inspector.md` (`scripts/inspect_mcp.py`).

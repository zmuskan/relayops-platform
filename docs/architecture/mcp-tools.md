# MCP tools, resources, and prompts

Transport is stdio; the agent starts the MCP server as a local child process. MCP server tools use `relay_tools`. Model-selected tool calls are permitted only during `investigate`, and that stage is capped at 6 calls. The client wrapper injects `customer_id` from the ticket into every investigate call; the model never supplies it. Each investigate tool returns not-found for records belonging to another customer.

Types use Pydantic-style notation. Times are timezone-aware UTC; money amounts use integer paise.

## Tools

All IDs are `int` (Postgres `bigint`, see `erd.md`) except `run_id`, which is a UUID; `staff_id` is an `int`. "Injected" fields are added by the MCP client wrapper from the run state and are never accepted from the model.

| Tool | Stage; caller | Model-supplied input | Injected | Output |
|---|---|---|---|---|
| `get_customer_profile` | investigate; model | *(none)* | `customer_id` | `{customer_code, full_name, kyc_status, accounts: [{account_id, masked_account_number, status}], cards: [{card_id, last4, status}]}` |
| `get_account_summary` | investigate; model | `{account_id: int}` | `customer_id` | `{account_id, masked_account_number, account_type, status, balance_paise: int}` or not-found |
| `get_transaction_history` | investigate; model | `{account_id: int, since: date \| None, limit: int = 20 (1–50)}` | `customer_id` | `{transactions: [{transaction_id, direction, amount_paise, rail, status, merchant, created_at}]}` or not-found |
| `get_transaction_status` | investigate; model | `{transaction_id: int}` | `customer_id` | `{transaction_id, status, amount_paise, updated_at, reversed_by_transaction_id: int \| None}` or not-found |
| `get_transfer_details` | investigate; model | `{transaction_id: int}` *or* `{reference: str}` | `customer_id` | `{transaction_id, rail, reference, counterparty, direction, amount_paise, status, created_at, updated_at, reversed_by_transaction_id}` or not-found |
| `get_ticket_history` | investigate; model | *(none)* | `customer_id`, current `ticket_id` (excluded from results) | `{tickets: [{ticket_code, status, subject, opened_at, workflow}]}` |
| `search_knowledge_base` | investigate; model | `{query: str (1–500 chars)}` | *(none: policies are not customer data)* | `{chunks: [{source_id, version, section, content, score}]}` — current versions only |
| `propose_refund` | propose; agent code | `{action_type: "reversal" \| "refund" \| "card_unblock", transaction_id: int \| None, card_id: int \| None}` (exactly one target, matching action type) | `run_id`, `ticket_id`, `customer_id` | `{proposal_id, status: "pending_approval", existing: bool, amount_paise: int \| None}`. Amount and account come from the DB row. Duplicate → the existing proposal (partial unique index). |
| `create_escalation` | propose / escalate; agent code | `{reason: one of erd.md escalation reasons}` | `run_id`, `ticket_id` | `{escalation_id}` |
| `execute_approved_action` | execute; agent code after resume | `{proposal_id: int}` | `run_id` | `{proposal_id, status, reason, execution_result}` (the function's `(status, reason, result)` row); already executed → stored result. Calls the SECURITY DEFINER DB function. |

Not-found is returned (not an error) when a record exists but belongs to another customer, so ownership is not leaked.

The `relay_tools` role: SELECT on operational data; INSERT `action_proposals`, `escalations`, `audit_events`; EXECUTE `execute_approved_action`. No INSERT on `tool_invocations` and no UPDATE on approvals, staff, transactions, accounts or action_proposals.

### Execute function checks

Exact order and effects: `docs/security/permissions.md` ("execute_approved_action — checks in order"). That document is authoritative.

### Tool call audit

Every call (including refused ones) writes a `tool_invocations` row; columns in `erd.md`. The MCP client wrapper, running as `relay_app`, is the only writer of that table (`relay_app`: SELECT, INSERT; `relay_tools` has no INSERT).

## MCP resources

The agent never reads MCP resources; they exist for MCP Inspector and human use.

| Resource name | URI | Content |
|---|---|---|
| `customer_case_summary` | `relayops://customers/{customer_id}/case-summary` | `customer_id: int`; payload = the `get_customer_profile` output |
| `policy_document` | `relayops://policies/{source_id}/{version}` | Policy document text with source ID and version (explicit version, consistent with cited policy identifiers) |
| `account_context` | `relayops://customers/{customer_id}/accounts/{account_id}` | `customer_id: int`, `account_id: int`; payload = the `get_account_summary` output |

The stdio server has no authentication: anyone who launches it locally can read any customer's resources. This is accepted for a local demo and is also listed under the demo shortcuts in `docs/security/permissions.md`.

The embedding and reranker models load in both the agent process (`retrieve`) and the MCP server (`search_knowledge_base`). This costs memory on a 14 GB machine; revisit in Phase 4.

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
| execute | `execute_approved_action` (called by code, only after approval resumes the graph) | none |
| all others | none | none |

# MCP tools, resources, and prompts

Transport is stdio; the agent starts the MCP server as a local child process. MCP server tools use `relay_tools`. Model-selected tool calls are permitted only during `investigate`, and that stage is capped at 6 calls. The client wrapper injects `customer_id` from the ticket into every investigate call; the model never supplies it. Each investigate tool returns not-found for records belonging to another customer.

Field schemas not defined by the design are marked **[DRAFT CHOICE: …]**. Types use Pydantic-style notation. Times are timezone-aware UTC; money amounts use integer paise.

## Tools

IDs are `int` (Postgres `bigint`, see `erd.md`); `run_id` is a UUID. "Injected" fields are added by the MCP client wrapper from the run state and are never accepted from the model.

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
| `execute_approved_action` | execute; agent code after resume | `{proposal_id: int}` | `run_id` | `{proposal_id, status, execution_result}`; already executed → stored result. Calls the SECURITY DEFINER DB function. |

Not-found is returned (not an error) when a record exists but belongs to another customer, so ownership is not leaked.

The `relay_tools` role: SELECT on operational data; INSERT `action_proposals`, `escalations`, `tool_invocations`, `audit_events`; EXECUTE the DB function. No UPDATE on approvals, staff, transactions, accounts or action_proposals.

### Execute function checks

Exact order and effects: `docs/security/permissions.md` ("execute_approved_action — checks in order"). That document is authoritative.

### Tool call audit

Every call (including refused ones) writes a `tool_invocations` row; columns in `erd.md`.

## MCP resources

The design calls for customer case summaries, policy documents, and account context, but specifies no resource URIs or resource payload schemas.

| Resource name / URI | Content |
|---|---|
| **[DRAFT CHOICE: `customer_case_summary` / `relayops://customers/{customer_id}/case-summary`]** | **[DRAFT CHOICE: customer-scoped summary for the active case; fields unspecified]** |
| **[DRAFT CHOICE: `policy_document` / `relayops://policies/{source_id}/{version}`]** | Policy document text with source ID and version, consistent with cited policy identifiers |
| **[DRAFT CHOICE: `account_context` / `relayops://customers/{customer_id}/accounts/{account_id}`]** | **[DRAFT CHOICE: customer-scoped account context; fields unspecified]** |

## MCP prompts

The design names an investigation template and an escalation template but gives no prompt text, arguments, or URI convention.

| Prompt name | Arguments |
|---|---|
| **[DRAFT CHOICE: `investigation_template`]** | **[DRAFT CHOICE: `{ticket_text: str, customer_id: str}`; customer ID is wrapper context and must not be passed to investigate tools as a model argument]** |
| **[DRAFT CHOICE: `escalation_template`]** | **[DRAFT CHOICE: `{reason: str, evidence_summary: str}`]** |

## Per-stage allow-list (design §5)

| Stage | Allowed tools |
|---|---|
| investigate | `get_customer_profile`, `get_account_summary`, `get_transaction_history`, `get_transaction_status`, `get_transfer_details`, `get_ticket_history`, `search_knowledge_base` |
| propose | `propose_refund`, `create_escalation` (called by code, not the model) |
| execute | `execute_approved_action` (called by code, only after approval resumes the graph) |
| all others | none |

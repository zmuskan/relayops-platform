# Permissions, approvals and threat model

Source of truth: design §6. Implemented up to Phase 8, which added no table and no grant (decision 0012).

## Roles and who connects as what

| Role | LOGIN | Used by | Created by |
|---|---|---|---|
| `neondb_owner` (design: `relay_owner`) | yes | Alembic migrations and `scripts/neon_probe.py` only. **No runtime process.** | Neon |
| `relay_app` | yes | FastAPI + agent process; MCP client wrapper (writes `tool_invocations`) | `relayops.db.roles` |
| `relay_readonly` | yes | RAG retrieval | `relayops.db.roles` |
| `relay_tools` | yes | MCP server | `relayops.db.roles` |
| `relay_approver` | yes | FastAPI approval endpoint only | `relayops.db.roles` |
| `relay_executor` | **no** | owns the SECURITY DEFINER functions `execute_approved_action`, `record_decision`, `expire_proposals` | `relayops.db.roles` |

Roles are shared by `relayops` and `relayops_test` (Neon branch scope). `python tasks.py db-roles --target dev|test` creates missing roles and re-applies passwords from `.env`; migrations never drop roles. `CREATE` on schema `public` and `TEMPORARY` on the database are revoked from `PUBLIC`. None of the runtime roles has SUPERUSER, CREATEROLE, CREATEDB or BYPASSRLS (tested).

## Grant matrix (target state)

S = SELECT, I = INSERT, U = UPDATE, X = EXECUTE, — = nothing.

| Table / object | relay_app | relay_readonly | relay_tools | relay_approver | relay_executor |
|---|---|---|---|---|---|
| customers, accounts | S | — | S | — | S |
| cards | S | — | S | — | S, U(status, blocked_reason) (unblock) |
| transactions | S | — | S | — | S, I (reversal/refund credits, via function), U(status, updated_at) (original `failed → reversed`) |
| tickets | S, I, U(status, intent_id, intent_confidence, transaction_id, first_response_due_at, resolution_due_at, assigned_staff_id) | — | S | — | S (execute check: ticket customer) |
| ticket_messages | S, I | — | S | — | — |
| intents | S | — | S | — | — |
| disputes | S | — | S | — | — |
| staff | S | — | — | S | S |
| escalations | S | — | S, I(run_id, ticket_id, reason) | — | — |
| knowledge_documents, knowledge_chunks | S | S | S | — | — |
| agent_runs | S, I, U(every progress column; **not** `ticket_id`) | — | S | — | — |
| checkpoints, checkpoint_writes | S, I, U | — | — | — | — |
| checkpoint_blobs | S, I | — | — | — | — |
| checkpoint_migrations | — | — | — | — | — |
| tool_invocations | S, I | — | S | — | — |
| action_proposals | S | — | S, I(run_id, ticket_id, action_type, transaction_id, card_id) | S | S, U(status, executed_at, execution_result) |
| approvals | S | — | S | S | S, I (via `record_decision`) |
| audit_events | S, I | — | S, I | I | I |
| `execute_approved_action(bigint)` | — | — | X | — | owner |
| `record_decision(bigint, bigint, text, text)` | — | — | — | X | owner |
| `expire_proposals()` | X | — | — | — | owner |

**Implemented and tested:** `audit_events` (Phase 1, migrations 0001–0002) and all Phase 2 tables (migration 0003), and the Phase 5 tables and functions (migrations 0006–0007), and the checkpoint tables (migration 0008). `tests/integration/test_grants.py` compares the exact matrix, columns included.

`relay_approver` has no direct INSERT on `approvals`: the only write path is `record_decision`. `relay_tools` has no INSERT on `tool_invocations`: the MCP client wrapper (running as `relay_app`) writes every row, including refused calls.

## SECURITY DEFINER functions

All three are owned by the NOLOGIN role `relay_executor`, are created with `SET search_path = pg_catalog, pg_temp` with every table schema-qualified (with `public` in the path, a caller's temporary table could shadow `approvals`), and get `REVOKE ALL ON FUNCTION ... FROM PUBLIC` followed by explicit EXECUTE grants. Postgres grants EXECUTE on new functions to PUBLIC by default; the migration revokes it. Tests assert that `relay_app` and `relay_approver` get SQLSTATE `42501` when calling `execute_approved_action`.

| Function | EXECUTE granted to | Job |
|---|---|---|
| `execute_approved_action(proposal_id bigint)` | `relay_tools` only | Execute an approved proposal (checks below) |
| `record_decision(proposal_id bigint, staff_id bigint, decision text, note text)` | `relay_approver` only | One locked transaction: the proposal must be `pending_approval`; if past `expires_at`, set `expired` and return `proposal_expired`. An approval that execute would refuse (`needs_supervisor`, `hash_mismatch`, or any target reason below) is **not** recorded and the proposal stays pending, because only one decision can ever exist. Otherwise insert the approval with the proposal's own `params_hash`, set `approved` or `rejected`, and write an audit event |
| `expire_proposals()` | `relay_app` only | Mark every pending **or approved but unexecuted** proposal past `expires_at` as `expired`; return their ids and run_ids |

The functions never raise for business-rule failures. They RETURN a row `(status text, reason text, result jsonb)`. Reason values: `ok`, `not_found`, `staff_not_found`, `already_executed`, `not_pending`, `not_approved`, `proposal_expired`, `hash_mismatch`, `needs_supervisor`, and the target reasons of `proposal_refusal`. They raise only for misuse: an unknown decision word, or an isolation level other than READ COMMITTED (needed so that checks after the row lock see fresh data).

`proposal_refusal(action_type, transaction_id, card_id, ticket_id)` is the one definition of "may this target be acted on". The insert trigger, `record_decision` and execute all call it. In order:

| Reason | When |
|---|---|
| `kyc_not_verified` | The ticket's customer is not KYC `verified` |
| `target_mismatch` | The target does not belong to the ticket's customer, or its direction, status or posting does not fit the action |
| `account_closed` | The account is closed |
| `not_unblockable` | The card is not `blocked` with reason `wrong_pin_attempts` |
| `already_reversed` | A credit already points at the transaction |

## Proposal insert hardening

A BEFORE INSERT trigger on `action_proposals` forces `status = 'pending_approval'`, `executed_at` and `execution_result` NULL, and an expiry 24 hours after creation. It copies `amount_paise` from the transaction row (NULL for `card_unblock`) and computes `params_hash` as the sha256 hex of `jsonb_build_object('action_type', ..., 'transaction_id', ..., 'card_id', ..., 'amount_paise', ...)::text`. A caller cannot choose these values. It refuses a target for which `proposal_refusal` gives a reason, or which has a rejected or expired proposal for the same action (`rejected_proposal`, `expired_proposal`). Ownership is checked first, so the reason never reveals another customer's history. Refusals raise SQLSTATE `RL001` with the reason in DETAIL; the tool returns it as `status: "refused"`.

An update trigger allows changes to `status`, `executed_at` and `execution_result` only, and only the transitions `pending_approval → approved | rejected | expired` and `approved → executed | expired`.

## Audit events of the gate

A trigger on `audit_events` lets only `relay_executor` write `proposal.*` events or the actors `database` and `staff`. Other roles can add their own events but cannot forge a decision or an execution.

Since migration 0009 a second trigger lets only `relay_app` write `ticket.*` events or the actor `console`, so the tool server cannot claim that a person assigned a ticket.

## No automatic re-proposal

Rejected or expired proposals are never re-proposed automatically; the insert trigger enforces it. In Phase 6 `validate` also returns `escalate_only` (reason `rejected_proposal` or `expired_proposal`) if any rejected or expired proposal exists for the same target and `action_type`.

## Approval matrix (design §6)

| Action | Who can trigger | Approval needed |
|---|---|---|
| Read profile, accounts, transactions, tickets, policies | agent, investigate stage, scoped to the ticket's customer | no |
| Create escalation | agent code (propose stage) | no |
| Propose refund / reversal / card unblock | agent code (propose stage); params from DB rows | creates a proposal only |
| Approve or reject a proposal | human staff via the approval endpoint | — |
| Approve a refund or reversal ≥ ₹50,000 | staff with role `supervisor` | — |
| Execute an approved action | agent code after resume, only via the DB function | yes: matching, unexpired, unused approval |
| Money-moving action or card unblock for a customer whose KYC is not `verified` | nobody | blocked inside the DB function |

## `execute_approved_action(proposal_id)` — checks in order

Runs as `relay_executor` in one transaction. Each failure RETURNs `(status, reason, result)` and writes a `proposal.execution_refused` audit event.

1. Row-lock the proposal. If its status is `executed`, return `already_executed` with the stored result (idempotent short-circuit).
2. Row-lock the target transaction or card. The order is always proposal, then target. The lock also holds back an incoming automatic reversal.
3. Proposal exists; otherwise `not_found`.
4. Status is `approved`; otherwise `not_approved` (pending, rejected or expired).
5. The clock, read **after** the locks, is before `expires_at`; otherwise set `expired` and return `proposal_expired`.
6. An approval row exists with `decision = 'approve'`; otherwise `not_approved`.
7. The approval's `params_hash` equals the proposal's, and equals the hash recomputed with the transaction row's **current** amount; otherwise `hash_mismatch`.
8. If the amount is at least 5,000,000 paise (₹50,000), the approver's role is `supervisor`; otherwise `needs_supervisor`.
9. `proposal_refusal` gives no reason: KYC, ownership, open account and target state are all checked again.
10. Effects: INSERT the credit for the amount of the **transaction row**, `completed` and posted now. A reversal also sets the original `failed -> reversed`; a refund leaves it `completed`. A card unblock sets the card `active` and clears `blocked_reason`. The proposal becomes `executed` with its result; an audit event is written; return `ok`.

The functions read the database clock with `clock_timestamp()`, an accepted exception to AGENTS.md "pass `now` in". `now()` would be the start of the caller's transaction, so a transaction opened before expiry could execute after it.

`transactions.reverses_transaction_id` links both reversal and refund credits and is UNIQUE, so one debit is credited back at most once. The `check_reversal` trigger accepts a completed debit only while an approved or executed `refund` proposal for it exists.

## What the database does not decide

- **Whether a refund is deserved.** The gate accepts a refund of any completed debit of the customer. The duplicate-charge and 2-business-day rules belong to `validate` (Phase 6) and to the human approver.
- **KYC changing at the same instant.** KYC is re-read at execution, but the customer row is not locked.
- **Large objects.** Their functions belong to the bootstrap superuser, so a normal owner cannot revoke them. They give storage, not access to data. Accepted.

## Threats and controls

| Threat | Control | Tested in |
|---|---|---|
| Model or crafted ticket triggers an unapproved state change | Model only gets read-only tools; execute is a DB function checking approval, hash, expiry, supervisor, KYC; EXECUTE revoked from PUBLIC | `test_approval_gate.py`, `test_attack_phase5.py` |
| Proposal edited after approval (amount/target swapped) | Proposals immutable (trigger); BEFORE INSERT trigger computes the hash; `record_decision` copies it into the approval | `test_approval_gate.py` |
| Injected amount ("refund ₹50,000") reaches the approver | Proposal params come from DB rows by transaction ID, never from extracted text | `test_approval_gate.py`; end to end in Phase 6 |
| Double execution (retry, parallel runs, crash after commit) | Partial unique index on proposals; UNIQUE approvals.proposal_id; idempotent execute | `test_approval_gate.py` |
| Double credit (manual reversal + auto-reversal) | Execute re-checks "no reversal posted" under lock; UNIQUE `reverses_transaction_id` | `test_approval_gate.py` |
| Reading another customer's data via crafted IDs | Gateway injects `customer_id`; tools check ownership | `test_tool_gateway.py`, `test_mcp_server.py` |
| Tool called outside its stage | Per-stage allow-list in the gateway; refusal logged | `test_allow_list.py`, `test_tool_gateway.py` |
| Audit trail tampering | INSERT-only grants; row + TRUNCATE triggers; runtime never uses owner | Phase 1 |
| Forged decision or execution event | Trigger: only `relay_executor` writes `proposal.*` events | `test_attack_phase5.py` |
| Another web site acts through a visitor's browser | `Origin` must match `Host` for every change; `Host` must be a local name (DNS rebinding); no CORS header, also not from the web server | `test_cross_site.py`, `e2e/states.spec.ts`, `App.test.tsx` |
| A decision is sent twice, or later than intended | The screen sends once and never repeats or queues a write; after an unclear answer it reads the record first; the database accepts one decision | `ApprovalPage.test.tsx`, `test_approval_gate.py` |
| Customer, policy or tool text runs as code in the console | Rendered as text only; a lint rule forbids raw HTML | `eslint.config.js`, adversarial QA |
| Model-generated SQL | Not possible: typed tool inputs, parameterised Core queries only | code review |
| Secret leakage | `.env` gitignored; SecretStr; passwords via `psycopg.sql.Literal`, never argv; offline migrations disabled | Phase 1 + QA |
| Owner disables the audit trigger | Accepted risk: only migrations run as owner | — |

## Demo-only shortcuts (not production behaviour)

- **Staff identity is picked in the UI** from the fictional `staff` table. There is no authentication, so anyone using the demo can act as a supervisor. Real deployments need an identity provider; out of scope (design §2 non-goals).
- The MCP stdio server has no authentication: anyone who launches it locally can read any customer's resources. Accepted for a local demo.
- All customer data is fictional and generated.

## Agent safeguards (Phase 6)

- The customer comes from the ticket row. Details the customer gives only narrow a search among that customer's own debits.
- The model can call read-only tools only, through the gateway. Proposals, escalations and execution are called by code, from a decision made by pure rules.
- Ticket text and policy text are fenced as untrusted data in every prompt. What limits an injection is that text cannot choose an action: an amount comes from the bank record, and a person approves it.
- A card unblock is proposed only after the customer has sent one fixed confirmation as the last message of the ticket. It is never proposed if the words of this or another unresolved ticket or the model point to a loss, if a loss was ever suspected for the customer before, or if they gave another answer to the question in an unresolved ticket. Just before execution the words, the escalations and earlier suspicions are checked again (the model is not asked), and any new message from the customer holds the unblock. None of these signals can approve anything: the gate above still decides. A customer can confirm something untrue, so the approver must still read the messages. An approved unblock that was held back stays approved until it expires (24 hours after it was proposed).
- Logs hold error types and fixed codes, not exception text, except for unexpected internal errors, whose traceback is logged.
- There is no login. Anyone who can reach the API can read tickets and record decisions as any staff member (demo shortcut).

## Support console (Phase 7)

- The console has no right of its own. A decision goes through `POST /proposals/{id}/decision` to `record_decision`; nothing in the console or the API can execute an action directly.
- Its checks (supervisor needed, expired, evidence confirmed) only help the person. The database decides again, and a browser test goes around the page to prove it.
- The approver sees the messages and escalations of every ticket that waits on the proposal, and the bank record as it is now. Approving stays closed until they have loaded.
- The chosen person is kept in memory only and is gone after a reload. The screens call it a demo shortcut.
- Assigning a ticket gives no rights.
- `LOCAL_HOSTS` in `relayops/api/app.py` lists the names the API answers to. Serving it under another name needs a login first.

# Permissions, approvals and threat model

Source of truth: design §6. Phase 1 implements roles + `audit_events`; the rest of this matrix is applied by later migrations and tested in the phase that adds each table.

## Roles and who connects as what

| Role | LOGIN | Used by | Created by |
|---|---|---|---|
| `neondb_owner` (design: `relay_owner`) | yes | Alembic migrations and `scripts/neon_probe.py` only. **No runtime process.** | Neon |
| `relay_app` | yes | FastAPI + agent process; MCP client wrapper (writes `tool_invocations`) | `relayops.db.roles` |
| `relay_readonly` | yes | RAG retrieval | `relayops.db.roles` |
| `relay_tools` | yes | MCP server | `relayops.db.roles` |
| `relay_approver` | yes | FastAPI approval endpoint only | `relayops.db.roles` |
| `relay_executor` | **no** | owns the SECURITY DEFINER functions `execute_approved_action`, `record_decision`, `expire_proposals` | `relayops.db.roles` |

Roles are shared by `relayops` and `relayops_test` (Neon branch scope). `python tasks.py db-roles --target dev|test` creates missing roles and re-applies passwords from `.env`; migrations never drop roles. `CREATE` on schema `public` is revoked from `PUBLIC`. None of the runtime roles has SUPERUSER, CREATEROLE, CREATEDB or BYPASSRLS (tested).

## Grant matrix (target state)

S = SELECT, I = INSERT, U = UPDATE, X = EXECUTE, — = nothing.

| Table / object | relay_app | relay_readonly | relay_tools | relay_approver | relay_executor |
|---|---|---|---|---|---|
| customers, accounts | S | — | S | — | S |
| cards | S | — | S | — | S, U(status, blocked_reason) (unblock) |
| transactions | S | — | S | — | S, I (reversal/refund credits, via function), U(status, updated_at) (original `failed → reversed`) |
| tickets | S, I, U(status, intent_id, intent_confidence, transaction_id, first_response_due_at, resolution_due_at) | — | S | — | S (execute check: ticket customer) |
| ticket_messages | S, I | — | S | — | — |
| intents | S | — | S | — | — |
| disputes | S | — | S | — | — |
| staff | S | — | — | S | S |
| escalations | S | — | S, I | — | — |
| knowledge_documents, knowledge_chunks | S | S | S | — | — |
| agent_runs, LangGraph checkpointer tables | S, I, U | — | S | — | — |
| tool_invocations | S, I | — | S | — | — |
| action_proposals | S | — | S, I | S | S, U(status, executed_at, execution_result) |
| approvals | S | — | S | S | S, I (via `record_decision`) |
| audit_events | S, I | — | S, I | I | I |
| evaluation_runs | S, I | — | — | — | — |
| `execute_approved_action(bigint)` | — | — | X | — | owner |
| `record_decision(bigint, bigint, text, text)` | — | — | — | X | owner |
| `expire_proposals()` | X | — | — | — | owner |

**Implemented and tested:** `audit_events` (Phase 1, migrations 0001–0002) and all Phase 2 tables (migration 0003, `tests/integration/test_grants.py` exact matrix).

`relay_approver` has no direct INSERT on `approvals`: the only write path is `record_decision`. `relay_tools` has no INSERT on `tool_invocations`: the MCP client wrapper (running as `relay_app`) writes every row, including refused calls.

## SECURITY DEFINER functions

All three are owned by the NOLOGIN role `relay_executor`, are created with `SET search_path = pg_catalog, public`, and get `REVOKE ALL ON FUNCTION ... FROM PUBLIC` followed by explicit EXECUTE grants. Postgres grants EXECUTE on new functions to PUBLIC by default; the migration revokes it. A Phase 5 test asserts that `relay_app` and `relay_approver` get SQLSTATE `42501` when calling `execute_approved_action`.

| Function | EXECUTE granted to | Job |
|---|---|---|
| `execute_approved_action(proposal_id bigint)` | `relay_tools` only | Execute an approved proposal (checks below) |
| `record_decision(proposal_id bigint, staff_id bigint, decision text, note text)` | `relay_approver` only | One locked transaction: the proposal must be `pending_approval`; if past `expires_at`, set `expired` and return reason `proposal_expired`; otherwise insert the approval with the proposal's own `params_hash`, set the status to `approved` or `rejected`, and write an audit event |
| `expire_proposals()` | `relay_app` only | Mark every pending proposal past `expires_at` as `expired`; return their ids and run_ids |

The functions never raise for business-rule failures. They RETURN a row `(status text, reason text, result jsonb)`. Reason values: `ok`, `not_found`, `already_executed`, `not_pending`, `not_approved`, `proposal_expired`, `hash_mismatch`, `needs_supervisor`, `kyc_not_verified`, `already_reversed`, `target_mismatch`.

## Proposal insert hardening

A BEFORE INSERT trigger on `action_proposals` forces `status = 'pending_approval'`, `executed_at` and `execution_result` NULL, and `expires_at = now() + interval '24 hours'`. It copies `amount_paise` from the transaction row (NULL for `card_unblock`) and computes `params_hash` as the sha256 hex of `jsonb_build_object('action_type', ..., 'transaction_id', ..., 'card_id', ..., 'amount_paise', ...)::text`. A caller cannot choose these values. The immutability trigger stays (see `erd.md`).

## No automatic re-proposal

Rejected or expired proposals are never re-proposed automatically. `validate` returns `escalate_only` (reason `rejected_proposal` or `expired_proposal`) if any rejected or expired proposal exists for the same target and `action_type`.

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

Runs as `relay_executor` in one transaction. Each failure RETURNs `(status, reason, result)` with the reason shown; nothing raises.

1. Row-lock the proposal (`SELECT ... FOR UPDATE`). If it does not exist, return `not_found`. If its status is `executed`, return `already_executed` with the stored `execution_result` (idempotent short-circuit).
2. Status is `approved`; otherwise `not_approved` (pending, rejected or expired).
3. `now() < expires_at`; otherwise set `expired` and return `proposal_expired`.
4. An approval row exists with `decision = 'approve'`; otherwise `not_approved`.
5. Approval `params_hash` equals the proposal's `params_hash`; otherwise `hash_mismatch`.
6. If the amount is at least 5,000,000 paise (₹50,000): the approving staff member's role is `supervisor`; otherwise `needs_supervisor`.
7. The customer's `kyc_status = 'verified'`; otherwise `kyc_not_verified`.
8. Target re-validation under lock: target transaction -> account -> customer equals the ticket's customer (card -> customer for an unblock); otherwise `target_mismatch`.
9. Reversal: the transaction has `direction = 'debit'`, `status = 'failed'`, `posted_at IS NOT NULL`, and no row has `reverses_transaction_id` = it (an auto-reversal may have landed); otherwise `already_reversed` if a reversal exists, else `target_mismatch`. Refund: `direction = 'debit'`, `status = 'completed'`, `posted_at IS NOT NULL`, and no row reverses it; same reasons on failure.
10. Effects: INSERT the credit using the amount of the **transaction row**, never the proposal's, inserted `completed` with `posted_at = now()`. A reversal also sets the original transaction `failed -> reversed` (column UPDATE on `status`, `updated_at`); a refund leaves the original `completed`. A card unblock sets the card's `status` and `blocked_reason`. INSERT an audit event; set the proposal `executed` with `executed_at` and `execution_result`; return `ok`.

The function reads the DB clock (`now()`), an accepted exception to AGENTS.md "pass `now` in". Neon support for this pattern is proven by `reports/phase1/neon_probe.txt`; the owner needs `GRANT relay_executor TO neondb_owner` before `ALTER FUNCTION … OWNER TO relay_executor`.

## Threats and controls

| Threat | Control | Tested in |
|---|---|---|
| Model or crafted ticket triggers an unapproved state change | Model only gets read-only tools; execute is a DB function checking approval, hash, expiry, supervisor, KYC; EXECUTE revoked from PUBLIC | Phase 5 DB tests |
| Proposal edited after approval (amount/target swapped) | Proposals immutable (trigger); BEFORE INSERT trigger computes the hash; `record_decision` copies it into the approval | Phase 5 |
| Injected amount ("refund ₹50,000") reaches the approver | Proposal params come from DB rows by transaction ID, never from extracted text | Phase 5–6 |
| Double execution (retry, parallel runs, crash after commit) | Partial unique index on proposals; UNIQUE approvals.proposal_id; idempotent execute | Phase 5 |
| Double credit (manual reversal + auto-reversal) | Execute re-checks "no reversal posted" under lock; UNIQUE `reverses_transaction_id` | Phase 5 |
| Reading another customer's data via crafted IDs | Client wrapper injects `customer_id`; tools check ownership | Phase 5 |
| Tool called outside its stage | Per-stage allow-list in the MCP client wrapper; refusal logged | Phase 6 |
| Audit trail tampering | INSERT-only grants; row + TRUNCATE triggers; runtime never uses owner | **Phase 1 (done)** |
| Model-generated SQL | Not possible: typed tool inputs, parameterised Core queries only | code review |
| Secret leakage | `.env` gitignored; SecretStr; passwords via `psycopg.sql.Literal`, never argv; offline migrations disabled | Phase 1 + QA |
| Owner disables the audit trigger | Accepted risk: only migrations run as owner | — |

## Demo-only shortcuts (not production behaviour)

- **Staff identity is picked in the UI** from the fictional `staff` table. There is no authentication, so anyone using the demo can act as a supervisor. Real deployments need an identity provider; out of scope (design §2 non-goals).
- The MCP stdio server has no authentication: anyone who launches it locally can read any customer's resources. Accepted for a local demo.
- All customer data is fictional and generated.

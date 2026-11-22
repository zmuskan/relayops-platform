# Permissions, approvals and threat model

Source of truth: design §6. Phase 1 implements roles + `audit_events`; the rest of this matrix is applied by later migrations and tested in the phase that adds each table.

## Roles and who connects as what

| Role | LOGIN | Used by | Created by |
|---|---|---|---|
| `neondb_owner` (design: `relay_owner`) | yes | Alembic migrations and `scripts/neon_probe.py` only. **No runtime process.** | Neon |
| `relay_app` | yes | FastAPI + agent process | `relayops.db.roles` |
| `relay_readonly` | yes | RAG retrieval | `relayops.db.roles` |
| `relay_tools` | yes | MCP server | `relayops.db.roles` |
| `relay_approver` | yes | FastAPI approval endpoint only | `relayops.db.roles` |
| `relay_executor` | **no** | owns `execute_approved_action()` (SECURITY DEFINER) | `relayops.db.roles` |

Roles are shared by `relayops` and `relayops_test` (Neon branch scope). `python tasks.py db-roles --target dev|test` creates missing roles and re-applies passwords from `.env`; migrations never drop roles. `CREATE` on schema `public` is revoked from `PUBLIC`. None of the runtime roles has SUPERUSER, CREATEROLE, CREATEDB or BYPASSRLS (tested).

## Grant matrix (target state)

S = SELECT, I = INSERT, U = UPDATE, X = EXECUTE, — = nothing.

| Table / object | relay_app | relay_readonly | relay_tools | relay_approver | relay_executor |
|---|---|---|---|---|---|
| customers, accounts, cards | S | — | S | — | S |
| transactions | S | — | S | — | S, I (reversal credits only, via function) |
| tickets | S, I, U(status, intent, due dates) | — | S | S | — |
| ticket_messages | S, I | — | S | — | — |
| intents | S | — | S | — | — |
| disputes | S | — | S | — | — |
| staff | S | — | — | S | S |
| escalations | S | — | S, I | — | — |
| knowledge_documents, knowledge_chunks | S | S | S | — | — |
| agent_runs, LangGraph checkpointer tables | S, I, U | — | S | S | — |
| tool_invocations | S | — | S, I | — | — |
| action_proposals | S | — | S, I | S | S, U(status, executed_at, execution_result) |
| approvals | S | — | S | S, I | S |
| audit_events | S, I | — | S, I | S, I | I |
| evaluation_runs | S, I | — | — | — | — |
| `execute_approved_action(bigint)` | — | — | X | — | owner |

**Implemented and tested in Phase 1:** the `audit_events` row only.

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

Runs as `relay_executor` in one transaction, row-locking the proposal (`SELECT … FOR UPDATE`):

1. Proposal exists. If its status is `executed`, return the stored `execution_result` (idempotent).
2. Status is `approved` (not pending, rejected or expired).
3. `now() < expires_at` (24 h after the proposal was created); otherwise set `expired` and stop.
4. An approval row exists with `decision = 'approve'`.
5. Approval `params_hash` equals the proposal's `params_hash`.
6. If `amount_paise ≥ 5,000,000` (₹50,000): the approving staff member's role is `supervisor`.
7. The customer's `kyc_status = 'verified'`.
8. For a reversal: the original transaction is `failed` and **no** row has `reverses_transaction_id` = it (an auto-reversal may have landed).
9. Effects: INSERT the reversal/refund credit (or set the card's status for an unblock), INSERT an audit event, set the proposal `executed` with `executed_at` and `execution_result`.

The function reads the DB clock (`now()`), an accepted exception to AGENTS.md "pass `now` in". Neon support for this pattern is proven by `reports/phase1/neon_probe.txt`; the owner needs `GRANT relay_executor TO neondb_owner` before `ALTER FUNCTION … OWNER TO relay_executor`.

## Threats and controls

| Threat | Control | Tested in |
|---|---|---|
| Model or crafted ticket triggers an unapproved state change | Model only gets read-only tools; execute is a DB function checking approval, hash, expiry, supervisor, KYC | Phase 5 DB tests |
| Proposal edited after approval (amount/target swapped) | Proposals immutable (trigger); approval stores params hash | Phase 5 |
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
- All customer data is fictional and generated.

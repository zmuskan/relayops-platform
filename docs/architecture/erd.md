# Data model (ERD)

Source of truth: design §6 and §7. This document fixes column names and constraints for Phase 2 migrations. `audit_events` already exists (migration 0001); Phase 2 added the operational and knowledge tables, Phase 5 the runs, proposals, approvals and escalations (migrations 0006–0007), Phase 6 the checkpoint tables (0008), Phase 7 `tickets.assigned_staff_id` (0009). `evaluation_runs` is not built yet.

Conventions:
- Primary keys: `bigint GENERATED ALWAYS AS IDENTITY` unless an external code is the natural key (noted). Identity columns are GENERATED ALWAYS; fixtures load explicit ids via COPY (verified on PG18).
- Migration 0004 adds DB triggers: a reversal credit on `transactions` must reference a failed or reversed debit on the same account with the same amount (since 0007 also a completed debit, if a `refund` proposal for it is approved or executed); `tickets.transaction_id` must belong to the ticket's customer.
- Money: `bigint` **paise**, `CHECK (amount_paise > 0)`. Never floats.
- Time: `timestamptz`, stored UTC. Business-day logic uses IST (design §8).
- Status columns are `text` with a `CHECK (status IN (...))` list; transitions enforced in code and integrity tests.
- Every FK column is indexed.

## Diagram

```mermaid
erDiagram
    customers ||--o{ accounts : owns
    customers ||--o{ tickets : raises
    accounts  ||--o{ transactions : posts
    accounts  ||--o{ cards : "linked to"
    transactions ||--o| transactions : "reversed by"
    tickets   ||--o{ ticket_messages : contains
    tickets   }o--o| intents : "classified as"
    tickets   ||--o{ agent_runs : "investigated by"
    tickets   ||--o{ escalations : "escalated as"
    transactions ||--o{ disputes : "disputed in"
    agent_runs ||--o{ tool_invocations : makes
    agent_runs ||--o{ action_proposals : proposes
    action_proposals }o--|| transactions : targets
    action_proposals ||--o| approvals : "decided by"
    staff     ||--o{ approvals : decides
    staff     |o--o{ tickets : "looks after"
    knowledge_documents ||--o{ knowledge_chunks : "split into"
    agent_runs ||--o{ audit_events : "logs (logical, no FK)"
    tickets   }o--o| transactions : "is about"
```

## Tables

### Operational (Phase 2)

**customers** — `id` PK · `customer_code text UNIQUE NOT NULL` (e.g. `CUST-0042`) · `full_name text NOT NULL` · `email text UNIQUE NOT NULL` · `phone text NOT NULL` · `kyc_status text NOT NULL CHECK IN ('verified','pending','rejected')` · `created_at timestamptz NOT NULL`.

**accounts** — `id` PK · `customer_id → customers NOT NULL` · `account_number text UNIQUE NOT NULL` (displayed masked to last 4) · `account_type text NOT NULL CHECK IN ('savings','current')` · `status text NOT NULL CHECK IN ('active','frozen','closed')` · `opening_balance_paise bigint NOT NULL CHECK (>= 0)` · `opened_at timestamptz NOT NULL`. Balance is **derived**: opening + Σ posted credits − Σ posted debits (posted = `posted_at IS NOT NULL`; design §7).

**cards** — `id` PK · `account_id → accounts NOT NULL` · `last4 text NOT NULL CHECK (last4 ~ '^[0-9]{4}$')` · `status text NOT NULL CHECK IN ('active','blocked','expired','replaced')` · `blocked_reason text NULL` · `issued_at timestamptz NOT NULL`.

**transactions** — `id` PK · `account_id → accounts NOT NULL` · `direction text NOT NULL CHECK IN ('debit','credit')` · `amount_paise bigint NOT NULL CHECK (> 0)` · `rail text NOT NULL CHECK IN ('UPI','IMPS','NEFT','CARD')` · `status text NOT NULL CHECK IN ('initiated','pending','completed','failed','reversed')` · `reference text UNIQUE NOT NULL` (UTR-like) · `counterparty text NOT NULL` · `merchant text NULL` (card/UPI merchant; duplicate-charge rule) · `reverses_transaction_id → transactions NULL UNIQUE` (a reversal credit points at the original; UNIQUE ⇒ at most one reversal per original) · `posted_at timestamptz NULL` · `created_at timestamptz NOT NULL` · `updated_at timestamptz NOT NULL`.
- `CHECK (reverses_transaction_id IS NULL OR direction = 'credit')`.
- Posting CHECKs: `initiated` → `posted_at IS NULL`; `completed` / `reversed` → `posted_at IS NOT NULL`; `pending` / `failed` → either.
- Indexes: `(account_id, created_at)`, `(status)`, `(merchant, amount_paise, created_at)`.
- Transitions: `initiated → pending → completed`; `initiated → pending → failed`; `failed → reversed` only when a reversal row exists (done by `execute_approved_action`, which updates the original's `status` and `updated_at`).

**tickets** — `id` PK · `ticket_code text UNIQUE NOT NULL` · `customer_id → customers NOT NULL` · `subject text NOT NULL` · `status text NOT NULL CHECK IN ('open','investigating','awaiting_approval','awaiting_customer','escalated','resolved')` · `intent_id → intents NULL` · `intent_confidence real NULL CHECK (0..1)` · `transaction_id → transactions NULL` (set by code after `investigate`; used to count prior contacts and find the first contact) · `opened_at timestamptz NOT NULL` · `first_response_due_at timestamptz NULL` · `resolution_due_at timestamptz NULL` · `assigned_staff_id → staff NULL` (migration 0009; information for people, read by no rule or gate).

**ticket_messages** — `id` PK · `ticket_id → tickets NOT NULL` · `sender text NOT NULL CHECK IN ('customer','agent','staff')` · `body text NOT NULL` · `sent_at timestamptz NOT NULL`. Index `(ticket_id, sent_at)`.

**intents** — `id` PK · `label text UNIQUE NOT NULL` (BANKING77 label) · `workflow text NOT NULL CHECK IN ('failed_transfer','pending_transfer','duplicate_charge','card_problem','refund','verification','dispute','other')`.

**disputes** — `id` PK · `transaction_id → transactions NOT NULL` · `status text NOT NULL CHECK IN ('open','eligible','ineligible','resolved')` · `raised_at timestamptz NOT NULL`.

**staff** — `id` PK · `staff_code text UNIQUE NOT NULL` · `full_name text NOT NULL` · `role text NOT NULL CHECK IN ('agent','supervisor')`. Fictional; demo identity only (design §6.5).

**escalations** — `id` PK · `ticket_id → tickets NOT NULL` · `run_id → agent_runs NOT NULL` · `reason text NOT NULL CHECK IN ('repeat_contact','high_amount','incomplete_evidence','low_confidence','rejected_proposal','expired_proposal','action_refused','transfer_overdue','suspected_fraud','dispute_review')` · `created_at timestamptz NOT NULL` · `UNIQUE (run_id, reason)` · FK `(run_id, ticket_id) → agent_runs (id, ticket_id)`. Created in migration 0006; the last three reasons in 0008.

### Knowledge (Phase 4; table created in Phase 2)

**knowledge_documents** — `id` PK · `source_id text NOT NULL` (e.g. `POL-REFUND`) · `version int NOT NULL CHECK (> 0)` · `title text NOT NULL` · `effective_date date NOT NULL` · `superseded_by_version int NULL` · `metadata jsonb NOT NULL DEFAULT '{}'` · `UNIQUE (source_id, version)`.

**knowledge_chunks** — `id` PK · `document_id → knowledge_documents NOT NULL` · `section text NOT NULL` (retrieval labels use document + section, design §10) · `chunk_index int NOT NULL` · `content text NOT NULL` · `embedding vector(384) NOT NULL` (both candidate models output 384 dimensions) · `embedder text NOT NULL` (model id that produced the vector; migration 0005) · `UNIQUE (document_id, chunk_index)`.

### Agent and approvals (Phase 5)

**agent_runs** — `id uuid` PK · `ticket_id → tickets NOT NULL` · `status text NOT NULL CHECK IN ('running','awaiting_approval','completed','escalated','failed')` · `failure_reason text NULL` · `model_id text NULL` · `started_at timestamptz NOT NULL` · `finished_at timestamptz NULL` · `input_tokens int NOT NULL DEFAULT 0` · `output_tokens int NOT NULL DEFAULT 0` · `cost_usd_micros bigint NOT NULL DEFAULT 0` · `final_state jsonb NULL` · `awaiting_proposal_id → action_proposals NULL` (the proposal this run waits on; an earlier run may have made it) · `UNIQUE (id, ticket_id)`.
- Partial unique index: `(ticket_id) WHERE status IN ('running','awaiting_approval')` (one active run per ticket).

**tool_invocations** — `id` PK · `run_id → agent_runs NOT NULL` · `stage text NOT NULL` · `tool text NOT NULL` · `input jsonb NOT NULL` · `output jsonb NULL` · `allowed boolean NOT NULL` (false = refused by allow-list) · `error text NULL` · `started_at timestamptz NOT NULL` · `duration_ms int NOT NULL`.

**action_proposals** — `id` PK · `run_id → agent_runs NOT NULL` · `ticket_id → tickets NOT NULL` · `transaction_id → transactions NULL` · `card_id → cards NULL` · `action_type text NOT NULL CHECK IN ('reversal','refund','card_unblock')` · `amount_paise bigint NULL CHECK (> 0)` (copied from the DB row by the trigger, never from model text) · `params_hash text NOT NULL` (sha256 hex of the canonical JSON, computed by the BEFORE INSERT trigger) · `status text NOT NULL CHECK IN ('pending_approval','approved','rejected','expired','executed')` · `created_at timestamptz NOT NULL` · `expires_at timestamptz NOT NULL` (= created_at + 24 h) · `executed_at timestamptz NULL` · `execution_result jsonb NULL`.
- `CHECK ((action_type = 'card_unblock') = (card_id IS NOT NULL))`.
- FK `(run_id, ticket_id) → agent_runs (id, ticket_id)`: a proposal cannot name a ticket its run does not own.
- Partial unique index: `(transaction_id, action_type) WHERE status IN ('pending_approval','approved','executed')`. On `(card_id, action_type)` only `pending_approval` and `approved`: money goes back once, but a card can be blocked again.
- BEFORE INSERT trigger: forces `status = 'pending_approval'`, `executed_at` and `execution_result` NULL, `expires_at` = 24 h after creation; copies `amount_paise` from the transaction row (NULL for `card_unblock`); computes `params_hash` = sha256 hex of `jsonb_build_object('action_type', ..., 'transaction_id', ..., 'card_id', ..., 'amount_paise', ...)::text`. It also refuses targets that may not be acted on. There is no free `params` column. See `docs/security/permissions.md`.
- Immutability trigger: rejects UPDATE of any column except `status`, `executed_at`, `execution_result` (design §6.3). It also enforces the status transitions. Those columns change only inside DB functions.

**approvals** — `id` PK · `proposal_id → action_proposals NOT NULL UNIQUE` · `staff_id → staff NOT NULL` · `decision text NOT NULL CHECK IN ('approve','reject')` · `params_hash text NOT NULL` (the proposal's own hash, copied by `record_decision`; must equal it at execute time) · `note text NULL` · `decided_at timestamptz NOT NULL`.

**audit_events** — exists (migration 0001): `id` identity PK · `occurred_at timestamptz NOT NULL DEFAULT now()` · `run_id uuid NULL` · `actor text NOT NULL` · `event_type text NOT NULL` · `payload jsonb NOT NULL DEFAULT '{}'`. Append-only (row + TRUNCATE triggers, SELECT + column-limited INSERT grants (migration 0002)). Only the approval functions can write `proposal.*` events (migration 0007).

**checkpoints, checkpoint_blobs, checkpoint_writes, checkpoint_migrations** — LangGraph's own tables (migration 0008, as `langgraph-checkpoint-postgres` 3.3.1 creates them). `thread_id` holds the run id as text, without a foreign key.

**evaluation_runs** — `id` PK · `kind text NOT NULL CHECK IN ('intent','retrieval','rag_answer','agent','regression')` · `model_id text NULL` · `config jsonb NOT NULL` · `metrics jsonb NOT NULL` · `report_path text NOT NULL` (file under `reports/`) · `git_commit text NOT NULL` · `started_at timestamptz NOT NULL` · `finished_at timestamptz NOT NULL`.

## Integrity tests (Phase 2)

- No orphan rows (every FK resolves; enforced by FKs, re-checked by test).
- For every account: derived balance = opening balance + Σ posted credits − Σ posted debits (posted = `posted_at IS NOT NULL`). A reversal credit is inserted `completed` with `posted_at = now()`; the original debit stays posted.
- Every `reversed` transaction has exactly one credit row with `reverses_transaction_id` pointing at it.
- Only the transitions above appear in fixtures.

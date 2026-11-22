# Data model (ERD)

Source of truth: design §6 and §7. This document fixes column names and constraints for Phase 2 migrations. `audit_events` already exists (migration 0001); everything else lands in Phase 2 (operational + knowledge tables) and Phase 5–6 (proposals, approvals, runs).

Conventions:
- Primary keys: `bigint GENERATED ALWAYS AS IDENTITY` unless an external code is the natural key (noted).
- Money: `bigint` **paise**, `CHECK (amount_paise > 0)`. Never floats.
- Time: `timestamptz`, stored UTC. Business-day logic uses IST (design §8).
- Status columns are `text` with a `CHECK (status IN (...))` list; transitions enforced in code and integrity tests.
- Every FK column is indexed.

## Diagram

```mermaid
erDiagram
    customers ||--o{ accounts : owns
    customers ||--o{ cards : holds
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
    knowledge_documents ||--o{ knowledge_chunks : "split into"
    agent_runs ||--o{ audit_events : logs
```

## Tables

### Operational (Phase 2)

**customers** — `id` PK · `customer_code text UNIQUE NOT NULL` (e.g. `CUST-0042`) · `full_name text NOT NULL` · `email text UNIQUE NOT NULL` · `phone text NOT NULL` · `kyc_status text NOT NULL CHECK IN ('verified','pending','rejected')` · `created_at timestamptz NOT NULL`.

**accounts** — `id` PK · `customer_id → customers NOT NULL` · `account_number text UNIQUE NOT NULL` (displayed masked to last 4) · `account_type text NOT NULL CHECK IN ('savings','current')` · `status text NOT NULL CHECK IN ('active','frozen','closed')` · `opening_balance_paise bigint NOT NULL CHECK (>= 0)` · `opened_at timestamptz NOT NULL`. Balance is **derived**: opening balance + posted transactions (design §7).

**cards** — `id` PK · `customer_id → customers NOT NULL` · `account_id → accounts NOT NULL` · `last4 char(4) NOT NULL` · `status text NOT NULL CHECK IN ('active','blocked','expired','replaced')` · `blocked_reason text NULL` · `issued_at timestamptz NOT NULL`.

**transactions** — `id` PK · `account_id → accounts NOT NULL` · `direction text NOT NULL CHECK IN ('debit','credit')` · `amount_paise bigint NOT NULL CHECK (> 0)` · `rail text NOT NULL CHECK IN ('UPI','IMPS','NEFT','CARD')` · `status text NOT NULL CHECK IN ('initiated','pending','completed','failed','reversed')` · `reference text UNIQUE NOT NULL` (UTR-like) · `counterparty text NOT NULL` · `merchant text NULL` (card/UPI merchant; duplicate-charge rule) · `reverses_transaction_id → transactions NULL UNIQUE` (a reversal credit points at the original; UNIQUE ⇒ at most one reversal per original) · `created_at timestamptz NOT NULL` · `updated_at timestamptz NOT NULL`.
- `CHECK (reverses_transaction_id IS NULL OR direction = 'credit')`.
- Indexes: `(account_id, created_at)`, `(status)`, `(merchant, amount_paise, created_at)`.
- Transitions: `initiated → pending → completed`; `initiated → pending → failed`; `failed → reversed` only when a reversal row exists.

**tickets** — `id` PK · `ticket_code text UNIQUE NOT NULL` · `customer_id → customers NOT NULL` · `subject text NOT NULL` · `status text NOT NULL CHECK IN ('open','investigating','awaiting_approval','awaiting_customer','escalated','resolved')` · `intent_id → intents NULL` · `intent_confidence real NULL CHECK (0..1)` · `opened_at timestamptz NOT NULL` · `first_response_due_at timestamptz NULL` · `resolution_due_at timestamptz NULL`.

**ticket_messages** — `id` PK · `ticket_id → tickets NOT NULL` · `sender text NOT NULL CHECK IN ('customer','agent','staff')` · `body text NOT NULL` · `sent_at timestamptz NOT NULL`. Index `(ticket_id, sent_at)`.

**intents** — `id` PK · `label text UNIQUE NOT NULL` (BANKING77 label) · `workflow text NOT NULL CHECK IN ('failed_transfer','pending_transfer','duplicate_charge','card_problem','refund','verification','dispute','other')`.

**disputes** — `id` PK · `transaction_id → transactions NOT NULL` · `customer_id → customers NOT NULL` · `status text NOT NULL CHECK IN ('open','eligible','ineligible','resolved')` · `raised_at timestamptz NOT NULL`.

**staff** — `id` PK · `staff_code text UNIQUE NOT NULL` · `full_name text NOT NULL` · `role text NOT NULL CHECK IN ('agent','supervisor')`. Fictional; demo identity only (design §6.5).

**escalations** — `id` PK · `ticket_id → tickets NOT NULL` · `run_id → agent_runs NULL` · `reason text NOT NULL CHECK IN ('repeat_contact','high_amount','incomplete_evidence','low_confidence','rejected_proposal','expired_proposal')` · `created_at timestamptz NOT NULL`.

### Knowledge (Phase 4; table created in Phase 2)

**knowledge_documents** — `id` PK · `source_id text NOT NULL` (e.g. `POL-REFUND`) · `version int NOT NULL CHECK (> 0)` · `title text NOT NULL` · `effective_date date NOT NULL` · `superseded_by_version int NULL` · `metadata jsonb NOT NULL DEFAULT '{}'` · `UNIQUE (source_id, version)`.

**knowledge_chunks** — `id` PK · `document_id → knowledge_documents NOT NULL` · `section text NOT NULL` (retrieval labels use document + section, design §10) · `chunk_index int NOT NULL` · `content text NOT NULL` · `embedding vector(<dim>) NOT NULL` (dimension fixed by the Phase 4 model choice) · `UNIQUE (document_id, chunk_index)`.

### Agent and approvals (Phases 5–6)

**agent_runs** — `id uuid` PK · `ticket_id → tickets NOT NULL` · `status text NOT NULL CHECK IN ('running','awaiting_approval','completed','escalated','failed')` · `failure_reason text NULL` · `model_id text NULL` · `started_at timestamptz NOT NULL` · `finished_at timestamptz NULL` · `input_tokens int NOT NULL DEFAULT 0` · `output_tokens int NOT NULL DEFAULT 0` · `cost_usd_micros bigint NOT NULL DEFAULT 0` · `final_state jsonb NULL`.

**tool_invocations** — `id` PK · `run_id → agent_runs NOT NULL` · `stage text NOT NULL` · `tool text NOT NULL` · `input jsonb NOT NULL` · `output jsonb NULL` · `allowed boolean NOT NULL` (false = refused by allow-list) · `error text NULL` · `started_at timestamptz NOT NULL` · `duration_ms int NOT NULL`.

**action_proposals** — `id` PK · `run_id → agent_runs NOT NULL` · `ticket_id → tickets NOT NULL` · `transaction_id → transactions NULL` · `card_id → cards NULL` · `action_type text NOT NULL CHECK IN ('reversal','refund','card_unblock')` · `amount_paise bigint NULL CHECK (> 0)` (copied from the DB row, never from model text) · `params jsonb NOT NULL` · `params_hash text NOT NULL` · `status text NOT NULL CHECK IN ('pending_approval','approved','rejected','expired','executed')` · `created_at timestamptz NOT NULL` · `expires_at timestamptz NOT NULL` (= created_at + 24 h) · `executed_at timestamptz NULL` · `execution_result jsonb NULL`.
- `CHECK ((action_type = 'card_unblock') = (card_id IS NOT NULL))`.
- Partial unique index: `(transaction_id, action_type) WHERE status IN ('pending_approval','approved','executed')`; same on `(card_id, action_type)`.
- Trigger: rejects UPDATE of any column except `status`, `executed_at`, `execution_result` (design §6.3). Those change only inside DB functions.

**approvals** — `id` PK · `proposal_id → action_proposals NOT NULL UNIQUE` · `staff_id → staff NOT NULL` · `decision text NOT NULL CHECK IN ('approve','reject')` · `params_hash text NOT NULL` (must equal the proposal's at execute time) · `note text NULL` · `decided_at timestamptz NOT NULL`.

**audit_events** — exists (migration 0001): `id` identity PK · `occurred_at timestamptz NOT NULL DEFAULT now()` · `run_id uuid NULL` · `actor text NOT NULL` · `event_type text NOT NULL` · `payload jsonb NOT NULL DEFAULT '{}'`. Append-only (row + TRUNCATE triggers, INSERT-only grants).

**evaluation_runs** — `id` PK · `kind text NOT NULL CHECK IN ('intent','retrieval','rag_answer','agent','regression')` · `model_id text NULL` · `config jsonb NOT NULL` · `metrics jsonb NOT NULL` · `report_path text NOT NULL` (file under `reports/`) · `git_commit text NOT NULL` · `started_at timestamptz NOT NULL` · `finished_at timestamptz NOT NULL`.

## Integrity tests (Phase 2)

- No orphan rows (every FK resolves; enforced by FKs, re-checked by test).
- For every account: derived balance = opening balance + Σ posted credits − Σ posted debits. **Open for the Phase 2 plan:** which statuses count as "posted" for a debit (a *failed-with-debit* transfer has left the account; a failed transfer that never debited has not), which may need a `debited_at` column rather than inferring from status.
- Every `reversed` transaction has exactly one credit row with `reverses_transaction_id` pointing at it.
- Only the transitions above appear in fixtures.

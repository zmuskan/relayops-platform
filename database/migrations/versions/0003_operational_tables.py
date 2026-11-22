"""Phase 2 tables (operational + knowledge) and their grants.

Columns, CHECKs and keys follow docs/architecture/erd.md; grants follow
docs/security/permissions.md (Phase 2 tables only). Literal SQL throughout.
Agent and approval tables arrive in Phases 5-6.

Safety-critical (grants): lead engineer only (AGENTS.md §5).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES_IN_CREATE_ORDER = (
    "customers",
    "accounts",
    "cards",
    "transactions",
    "intents",
    "tickets",
    "ticket_messages",
    "disputes",
    "staff",
    "knowledge_documents",
    "knowledge_chunks",
)


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE customers (
            id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            customer_code text NOT NULL UNIQUE,
            full_name     text NOT NULL,
            email         text NOT NULL UNIQUE,
            phone         text NOT NULL,
            kyc_status    text NOT NULL CHECK (kyc_status IN ('verified','pending','rejected')),
            created_at    timestamptz NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE accounts (
            id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            customer_id           bigint NOT NULL REFERENCES customers (id),
            account_number        text NOT NULL UNIQUE,
            account_type          text NOT NULL CHECK (account_type IN ('savings','current')),
            status                text NOT NULL CHECK (status IN ('active','frozen','closed')),
            opening_balance_paise bigint NOT NULL CHECK (opening_balance_paise >= 0),
            opened_at             timestamptz NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX accounts_customer_id ON accounts (customer_id)")
    op.execute(
        """
        CREATE TABLE cards (
            id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            account_id     bigint NOT NULL REFERENCES accounts (id),
            last4          text NOT NULL CHECK (last4 ~ '^[0-9]{4}$'),
            status         text NOT NULL
                           CHECK (status IN ('active','blocked','expired','replaced')),
            blocked_reason text NULL,
            issued_at      timestamptz NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX cards_account_id ON cards (account_id)")
    op.execute(
        """
        CREATE TABLE transactions (
            id                      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            account_id              bigint NOT NULL REFERENCES accounts (id),
            direction               text NOT NULL CHECK (direction IN ('debit','credit')),
            amount_paise            bigint NOT NULL CHECK (amount_paise > 0),
            rail                    text NOT NULL CHECK (rail IN ('UPI','IMPS','NEFT','CARD')),
            status                  text NOT NULL CHECK (
                                        status IN ('initiated','pending','completed',
                                                   'failed','reversed')),
            reference               text NOT NULL UNIQUE,
            counterparty            text NOT NULL,
            merchant                text NULL,
            reverses_transaction_id bigint NULL UNIQUE REFERENCES transactions (id),
            posted_at               timestamptz NULL,
            created_at              timestamptz NOT NULL,
            updated_at              timestamptz NOT NULL,
            CONSTRAINT reversal_is_credit
                CHECK (reverses_transaction_id IS NULL OR direction = 'credit'),
            CONSTRAINT initiated_not_posted
                CHECK (status <> 'initiated' OR posted_at IS NULL),
            CONSTRAINT settled_is_posted
                CHECK (status NOT IN ('completed','reversed') OR posted_at IS NOT NULL)
        )
        """
    )
    op.execute("CREATE INDEX transactions_account_created ON transactions (account_id, created_at)")
    op.execute("CREATE INDEX transactions_status ON transactions (status)")
    op.execute(
        "CREATE INDEX transactions_merchant_amount_created "
        "ON transactions (merchant, amount_paise, created_at)"
    )
    op.execute(
        """
        CREATE TABLE intents (
            id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            label    text NOT NULL UNIQUE,
            workflow text NOT NULL CHECK (workflow IN (
                         'failed_transfer','pending_transfer','duplicate_charge','card_problem',
                         'refund','verification','dispute','other'))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE tickets (
            id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ticket_code           text NOT NULL UNIQUE,
            customer_id           bigint NOT NULL REFERENCES customers (id),
            transaction_id        bigint NULL REFERENCES transactions (id),
            subject               text NOT NULL,
            status                text NOT NULL CHECK (status IN (
                                      'open','investigating','awaiting_approval',
                                      'awaiting_customer','escalated','resolved')),
            intent_id             bigint NULL REFERENCES intents (id),
            intent_confidence     real NULL
                                  CHECK (intent_confidence BETWEEN 0 AND 1),
            opened_at             timestamptz NOT NULL,
            first_response_due_at timestamptz NULL,
            resolution_due_at     timestamptz NULL
        )
        """
    )
    op.execute("CREATE INDEX tickets_customer_id ON tickets (customer_id)")
    op.execute("CREATE INDEX tickets_transaction_id ON tickets (transaction_id)")
    op.execute("CREATE INDEX tickets_intent_id ON tickets (intent_id)")
    op.execute(
        """
        CREATE TABLE ticket_messages (
            id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ticket_id bigint NOT NULL REFERENCES tickets (id),
            sender    text NOT NULL CHECK (sender IN ('customer','agent','staff')),
            body      text NOT NULL,
            sent_at   timestamptz NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX ticket_messages_ticket_sent ON ticket_messages (ticket_id, sent_at)")
    op.execute(
        """
        CREATE TABLE disputes (
            id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            transaction_id bigint NOT NULL REFERENCES transactions (id),
            status         text NOT NULL
                           CHECK (status IN ('open','eligible','ineligible','resolved')),
            raised_at      timestamptz NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX disputes_transaction_id ON disputes (transaction_id)")
    op.execute(
        """
        CREATE TABLE staff (
            id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            staff_code text NOT NULL UNIQUE,
            full_name  text NOT NULL,
            role       text NOT NULL CHECK (role IN ('agent','supervisor'))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE knowledge_documents (
            id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            source_id             text NOT NULL,
            version               integer NOT NULL CHECK (version > 0),
            title                 text NOT NULL,
            effective_date        date NOT NULL,
            superseded_by_version integer NULL,
            metadata              jsonb NOT NULL DEFAULT '{}'::jsonb,
            UNIQUE (source_id, version)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE knowledge_chunks (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            document_id bigint NOT NULL REFERENCES knowledge_documents (id),
            section     text NOT NULL,
            chunk_index integer NOT NULL,
            content     text NOT NULL,
            embedding   vector(384) NOT NULL,
            UNIQUE (document_id, chunk_index)
        )
        """
    )

    # Grants (docs/security/permissions.md). Start from nothing for every table.
    op.execute(
        "REVOKE ALL ON customers, accounts, cards, transactions, intents, tickets, "
        "ticket_messages, disputes, staff, knowledge_documents, knowledge_chunks FROM PUBLIC"
    )
    op.execute(
        "GRANT SELECT ON customers, accounts, cards, transactions, intents, tickets, "
        "ticket_messages, disputes, staff, knowledge_documents, knowledge_chunks TO relay_app"
    )
    op.execute("GRANT INSERT ON tickets, ticket_messages TO relay_app")
    op.execute(
        "GRANT UPDATE (status, intent_id, intent_confidence, transaction_id, "
        "first_response_due_at, resolution_due_at) ON tickets TO relay_app"
    )
    op.execute("GRANT SELECT ON knowledge_documents, knowledge_chunks TO relay_readonly")
    op.execute(
        "GRANT SELECT ON customers, accounts, cards, transactions, intents, tickets, "
        "ticket_messages, disputes, knowledge_documents, knowledge_chunks TO relay_tools"
    )
    op.execute("GRANT SELECT ON staff TO relay_approver")
    op.execute(
        "GRANT SELECT ON customers, accounts, cards, transactions, tickets, staff TO relay_executor"
    )


def downgrade() -> None:
    for table in reversed(TABLES_IN_CREATE_ORDER):
        op.execute(f"DROP TABLE IF EXISTS {table}")  # constant names, not input

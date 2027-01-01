"""SQLAlchemy Core table definitions: the one place runtime code gets column names from.

Mirrors docs/architecture/erd.md. Migrations stay literal SQL (so history never changes
when this file does); tests/integration/test_schema.py checks this file against the
live database column by column.
"""

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    REAL,
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

metadata = MetaData()

EMBEDDING_DIMENSIONS = 384
UNPRICED = "usage.unpriced"  # audit event: tokens were used and no price was configured


def _id() -> Column[int]:
    return Column("id", BigInteger, primary_key=True)


def _ts(name: str, nullable: bool = False) -> Column[object]:
    return Column(name, DateTime(timezone=True), nullable=nullable)


customers = Table(
    "customers",
    metadata,
    _id(),
    Column("customer_code", Text, nullable=False, unique=True),
    Column("full_name", Text, nullable=False),
    Column("email", Text, nullable=False, unique=True),
    Column("phone", Text, nullable=False),
    Column("kyc_status", Text, nullable=False),
    _ts("created_at"),
)

accounts = Table(
    "accounts",
    metadata,
    _id(),
    Column("customer_id", BigInteger, ForeignKey("customers.id"), nullable=False),
    Column("account_number", Text, nullable=False, unique=True),
    Column("account_type", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("opening_balance_paise", BigInteger, nullable=False),
    _ts("opened_at"),
)

cards = Table(
    "cards",
    metadata,
    _id(),
    Column("account_id", BigInteger, ForeignKey("accounts.id"), nullable=False),
    Column("last4", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("blocked_reason", Text, nullable=True),
    _ts("issued_at"),
)

transactions = Table(
    "transactions",
    metadata,
    _id(),
    Column("account_id", BigInteger, ForeignKey("accounts.id"), nullable=False),
    Column("direction", Text, nullable=False),
    Column("amount_paise", BigInteger, nullable=False),
    Column("rail", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("reference", Text, nullable=False, unique=True),
    Column("counterparty", Text, nullable=False),
    Column("merchant", Text, nullable=True),
    Column(
        "reverses_transaction_id",
        BigInteger,
        ForeignKey("transactions.id"),
        nullable=True,
        unique=True,
    ),
    _ts("posted_at", nullable=True),
    _ts("created_at"),
    _ts("updated_at"),
)

intents = Table(
    "intents",
    metadata,
    _id(),
    Column("label", Text, nullable=False, unique=True),
    Column("workflow", Text, nullable=False),
)

tickets = Table(
    "tickets",
    metadata,
    _id(),
    Column("ticket_code", Text, nullable=False, unique=True),
    Column("customer_id", BigInteger, ForeignKey("customers.id"), nullable=False),
    Column("transaction_id", BigInteger, ForeignKey("transactions.id"), nullable=True),
    Column("subject", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("intent_id", BigInteger, ForeignKey("intents.id"), nullable=True),
    Column("intent_confidence", REAL, nullable=True),
    _ts("opened_at"),
    _ts("first_response_due_at", nullable=True),
    _ts("resolution_due_at", nullable=True),
    Column("assigned_staff_id", BigInteger, ForeignKey("staff.id"), nullable=True),
)

ticket_messages = Table(
    "ticket_messages",
    metadata,
    _id(),
    Column("ticket_id", BigInteger, ForeignKey("tickets.id"), nullable=False),
    Column("sender", Text, nullable=False),
    Column("body", Text, nullable=False),
    _ts("sent_at"),
)

disputes = Table(
    "disputes",
    metadata,
    _id(),
    Column("transaction_id", BigInteger, ForeignKey("transactions.id"), nullable=False),
    Column("status", Text, nullable=False),
    _ts("raised_at"),
)

staff = Table(
    "staff",
    metadata,
    _id(),
    Column("staff_code", Text, nullable=False, unique=True),
    Column("full_name", Text, nullable=False),
    Column("role", Text, nullable=False),
)

knowledge_documents = Table(
    "knowledge_documents",
    metadata,
    _id(),
    Column("source_id", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("effective_date", Date, nullable=False),
    Column("superseded_by_version", Integer, nullable=True),
    Column("metadata", JSONB, nullable=False),
)

knowledge_chunks = Table(
    "knowledge_chunks",
    metadata,
    _id(),
    Column("document_id", BigInteger, ForeignKey("knowledge_documents.id"), nullable=False),
    Column("section", Text, nullable=False),
    Column("chunk_index", Integer, nullable=False),
    Column("content", Text, nullable=False),
    Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
    Column("embedder", Text, nullable=False),  # model id that produced `embedding`
)

audit_events = Table(
    "audit_events",
    metadata,
    _id(),
    _ts("occurred_at"),
    Column("run_id", UUID(as_uuid=True), nullable=True),
    Column("actor", Text, nullable=False),
    Column("event_type", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
)

agent_runs = Table(
    "agent_runs",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()),
    Column("ticket_id", BigInteger, ForeignKey("tickets.id"), nullable=False),
    Column("status", Text, nullable=False),
    Column("failure_reason", Text, nullable=True),
    Column("model_id", Text, nullable=True),
    _ts("started_at"),
    _ts("finished_at", nullable=True),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost_usd_micros", BigInteger, nullable=False),
    Column("final_state", JSONB, nullable=True),
    # use_alter: proposals also point at runs, so neither table can be created first.
    Column(
        "awaiting_proposal_id",
        BigInteger,
        ForeignKey("action_proposals.id", use_alter=True),
        nullable=True,
    ),
)

tool_invocations = Table(
    "tool_invocations",
    metadata,
    _id(),
    Column("run_id", UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False),
    Column("stage", Text, nullable=False),
    Column("tool", Text, nullable=False),
    Column("input", JSONB, nullable=False),
    Column("output", JSONB(none_as_null=True), nullable=True),
    Column("allowed", Boolean, nullable=False),
    Column("error", Text, nullable=True),
    _ts("started_at"),
    Column("duration_ms", Integer, nullable=False),
)

action_proposals = Table(
    "action_proposals",
    metadata,
    _id(),
    Column("run_id", UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False),
    Column("ticket_id", BigInteger, ForeignKey("tickets.id"), nullable=False),
    Column("transaction_id", BigInteger, ForeignKey("transactions.id"), nullable=True),
    Column("card_id", BigInteger, ForeignKey("cards.id"), nullable=True),
    Column("action_type", Text, nullable=False),
    Column("amount_paise", BigInteger, nullable=True),
    Column("params_hash", Text, nullable=False),
    Column("status", Text, nullable=False),
    _ts("created_at"),
    _ts("expires_at"),
    _ts("executed_at", nullable=True),
    Column("execution_result", JSONB, nullable=True),
)

approvals = Table(
    "approvals",
    metadata,
    _id(),
    Column(
        "proposal_id", BigInteger, ForeignKey("action_proposals.id"), nullable=False, unique=True
    ),
    Column("staff_id", BigInteger, ForeignKey("staff.id"), nullable=False),
    Column("decision", Text, nullable=False),
    Column("params_hash", Text, nullable=False),
    Column("note", Text, nullable=True),
    _ts("decided_at"),
)

escalations = Table(
    "escalations",
    metadata,
    _id(),
    Column("ticket_id", BigInteger, ForeignKey("tickets.id"), nullable=False),
    Column("run_id", UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False),
    Column("reason", Text, nullable=False),
    _ts("created_at"),
)

# Load / delete order respects foreign keys.
PHASE2_TABLES: tuple[Table, ...] = (
    customers,
    accounts,
    cards,
    transactions,
    intents,
    tickets,
    ticket_messages,
    disputes,
    staff,
    knowledge_documents,
    knowledge_chunks,
)

# Never loaded from fixtures: runs and staff decisions create these rows.
PHASE5_TABLES: tuple[Table, ...] = (
    agent_runs,
    tool_invocations,
    action_proposals,
    approvals,
    escalations,
)

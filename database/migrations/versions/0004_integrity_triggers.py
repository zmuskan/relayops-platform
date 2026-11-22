"""Cross-row integrity rules the CHECK constraints can't express (design §7).

1. A reversal credit must point at a debit on the same account, for the same amount,
   whose status is failed or reversed (only `failed -> reversed` exists), and must
   itself be `completed`.
2. A ticket may only link a transaction that belongs to the ticket's customer, so a
   runtime role with UPDATE on tickets.transaction_id can't attach another customer's
   payment.

Both raise SQLSTATE 23514 (check_violation). Literal SQL.

Safety-critical: lead engineer only (AGENTS.md §5).

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION check_reversal() RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            original transactions%ROWTYPE;
        BEGIN
            IF NEW.reverses_transaction_id IS NULL THEN
                RETURN NEW;
            END IF;
            SELECT * INTO original FROM transactions WHERE id = NEW.reverses_transaction_id;
            IF original.direction <> 'debit'
               OR original.status NOT IN ('failed', 'reversed')
               OR original.account_id <> NEW.account_id
               OR original.amount_paise <> NEW.amount_paise
               OR NEW.status <> 'completed' THEN
                RAISE EXCEPTION 'invalid reversal of transaction %', NEW.reverses_transaction_id
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER transactions_check_reversal "
        "BEFORE INSERT OR UPDATE OF reverses_transaction_id, account_id, amount_paise, status "
        "ON transactions FOR EACH ROW EXECUTE FUNCTION check_reversal()"
    )
    op.execute(
        """
        CREATE FUNCTION check_ticket_transaction_owner() RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            IF NEW.transaction_id IS NULL THEN
                RETURN NEW;
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM transactions t
                JOIN accounts a ON a.id = t.account_id
                WHERE t.id = NEW.transaction_id AND a.customer_id = NEW.customer_id
            ) THEN
                RAISE EXCEPTION 'transaction % does not belong to the ticket''s customer',
                    NEW.transaction_id
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER tickets_check_transaction_owner "
        "BEFORE INSERT OR UPDATE OF transaction_id, customer_id "
        "ON tickets FOR EACH ROW EXECUTE FUNCTION check_ticket_transaction_owner()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS tickets_check_transaction_owner ON tickets")
    op.execute("DROP FUNCTION IF EXISTS check_ticket_transaction_owner()")
    op.execute("DROP TRIGGER IF EXISTS transactions_check_reversal ON transactions")
    op.execute("DROP FUNCTION IF EXISTS check_reversal()")

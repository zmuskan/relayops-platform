"""Agent runs, tool calls, proposals, approvals and escalations, with their grants.

Columns follow docs/architecture/erd.md; grants follow docs/security/permissions.md.
The rules that act on these tables (triggers, decision and execute functions) are in 0007.

`relay_tools` gets column-limited INSERT so it cannot even name a status, amount, hash or
time. Composite foreign keys keep a proposal or escalation on the ticket its run owns.

Safety-critical (grants): lead engineer only (AGENTS.md §5).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE agent_runs (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            ticket_id       bigint NOT NULL REFERENCES tickets (id),
            status          text NOT NULL DEFAULT 'running' CHECK (status IN (
                                'running','awaiting_approval','completed','escalated','failed')),
            failure_reason  text NULL,
            model_id        text NULL,
            started_at      timestamptz NOT NULL DEFAULT now(),
            finished_at     timestamptz NULL,
            input_tokens    integer NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
            output_tokens   integer NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
            cost_usd_micros bigint NOT NULL DEFAULT 0 CHECK (cost_usd_micros >= 0),
            final_state     jsonb NULL,
            UNIQUE (id, ticket_id)
        )
        """
    )
    op.execute("CREATE INDEX agent_runs_ticket_id ON agent_runs (ticket_id)")
    op.execute(
        "CREATE UNIQUE INDEX agent_runs_one_active_per_ticket ON agent_runs (ticket_id) "
        "WHERE status IN ('running','awaiting_approval')"
    )
    op.execute(
        """
        CREATE TABLE tool_invocations (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_id      uuid NOT NULL REFERENCES agent_runs (id),
            stage       text NOT NULL,
            tool        text NOT NULL,
            input       jsonb NOT NULL,
            output      jsonb NULL,
            allowed     boolean NOT NULL,
            error       text NULL,
            started_at  timestamptz NOT NULL,
            duration_ms integer NOT NULL CHECK (duration_ms >= 0)
        )
        """
    )
    op.execute("CREATE INDEX tool_invocations_run_id ON tool_invocations (run_id, started_at)")
    op.execute(
        """
        CREATE TABLE action_proposals (
            id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_id           uuid NOT NULL,
            ticket_id        bigint NOT NULL REFERENCES tickets (id),
            transaction_id   bigint NULL REFERENCES transactions (id),
            card_id          bigint NULL REFERENCES cards (id),
            action_type      text NOT NULL
                             CHECK (action_type IN ('reversal','refund','card_unblock')),
            amount_paise     bigint NULL CHECK (amount_paise > 0),
            params_hash      text NOT NULL,
            status           text NOT NULL CHECK (status IN (
                                 'pending_approval','approved','rejected','expired','executed')),
            created_at       timestamptz NOT NULL,
            expires_at       timestamptz NOT NULL,
            executed_at      timestamptz NULL,
            execution_result jsonb NULL,
            FOREIGN KEY (run_id, ticket_id) REFERENCES agent_runs (id, ticket_id),
            CONSTRAINT proposal_has_one_matching_target CHECK (
                (action_type = 'card_unblock') = (card_id IS NOT NULL)
                AND (card_id IS NULL) = (transaction_id IS NOT NULL)),
            CONSTRAINT money_proposal_has_amount
                CHECK ((action_type = 'card_unblock') = (amount_paise IS NULL)),
            CONSTRAINT executed_has_result CHECK (
                (status = 'executed') = (executed_at IS NOT NULL)
                AND (status = 'executed') = (execution_result IS NOT NULL))
        )
        """
    )
    op.execute("CREATE INDEX action_proposals_run ON action_proposals (run_id, ticket_id)")
    op.execute("CREATE INDEX action_proposals_ticket_id ON action_proposals (ticket_id)")
    op.execute("CREATE INDEX action_proposals_transaction_id ON action_proposals (transaction_id)")
    op.execute("CREATE INDEX action_proposals_card_id ON action_proposals (card_id)")
    op.execute("CREATE INDEX action_proposals_status ON action_proposals (status, expires_at)")
    op.execute(
        "CREATE UNIQUE INDEX action_proposals_one_per_transaction "
        "ON action_proposals (transaction_id, action_type) "
        "WHERE status IN ('pending_approval','approved','executed')"
    )
    # Not 'executed': money goes back once, but a card can be blocked again later.
    op.execute(
        "CREATE UNIQUE INDEX action_proposals_one_open_per_card "
        "ON action_proposals (card_id, action_type) "
        "WHERE status IN ('pending_approval','approved')"
    )
    # A run may wait on a proposal an earlier, failed run made for the same target. Phase 6
    # resumes every run that waits on a decided proposal, not only the one that created it.
    op.execute(
        "ALTER TABLE agent_runs ADD COLUMN awaiting_proposal_id bigint NULL "
        "REFERENCES action_proposals (id)"
    )
    op.execute("CREATE INDEX agent_runs_awaiting_proposal ON agent_runs (awaiting_proposal_id)")
    op.execute(
        """
        CREATE TABLE approvals (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            proposal_id bigint NOT NULL UNIQUE REFERENCES action_proposals (id),
            staff_id    bigint NOT NULL REFERENCES staff (id),
            decision    text NOT NULL CHECK (decision IN ('approve','reject')),
            params_hash text NOT NULL,
            note        text NULL,
            decided_at  timestamptz NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX approvals_staff_id ON approvals (staff_id)")
    op.execute(
        """
        CREATE TABLE escalations (
            id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ticket_id  bigint NOT NULL REFERENCES tickets (id),
            run_id     uuid NOT NULL,
            reason     text NOT NULL CHECK (reason IN (
                           'repeat_contact','high_amount','incomplete_evidence','low_confidence',
                           'rejected_proposal','expired_proposal','action_refused')),
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (run_id, ticket_id) REFERENCES agent_runs (id, ticket_id),
            UNIQUE (run_id, reason)
        )
        """
    )
    op.execute("CREATE INDEX escalations_ticket_id ON escalations (ticket_id)")

    # Grants (docs/security/permissions.md). Start from nothing for every table.
    op.execute(
        "REVOKE ALL ON agent_runs, tool_invocations, action_proposals, approvals, escalations "
        "FROM PUBLIC"
    )
    op.execute(
        "GRANT SELECT ON agent_runs, tool_invocations, action_proposals, approvals, escalations "
        "TO relay_app"
    )
    # Not ticket_id: the customer a run may act for follows from it, so it never changes.
    op.execute(
        "GRANT INSERT, UPDATE (status, failure_reason, model_id, finished_at, input_tokens, "
        "output_tokens, cost_usd_micros, final_state, awaiting_proposal_id) "
        "ON agent_runs TO relay_app"
    )
    op.execute("GRANT INSERT ON tool_invocations TO relay_app")
    op.execute(
        "GRANT SELECT ON agent_runs, tool_invocations, action_proposals, approvals, escalations "
        "TO relay_tools"
    )
    op.execute(
        "GRANT INSERT (run_id, ticket_id, action_type, transaction_id, card_id) "
        "ON action_proposals TO relay_tools"
    )
    op.execute("GRANT INSERT (run_id, ticket_id, reason) ON escalations TO relay_tools")
    op.execute("GRANT SELECT ON action_proposals, approvals TO relay_approver")
    op.execute("GRANT SELECT ON action_proposals, approvals TO relay_executor")
    op.execute(
        "GRANT UPDATE (status, executed_at, execution_result) ON action_proposals TO relay_executor"
    )
    op.execute(
        "GRANT INSERT (proposal_id, staff_id, decision, params_hash, note, decided_at) "
        "ON approvals TO relay_executor"
    )
    op.execute(
        "GRANT INSERT (account_id, direction, amount_paise, rail, status, reference, counterparty, "
        "merchant, reverses_transaction_id, posted_at, created_at, updated_at), "
        "UPDATE (status, updated_at) ON transactions TO relay_executor"
    )
    op.execute("GRANT UPDATE (status, blocked_reason) ON cards TO relay_executor")
    op.execute(
        "GRANT INSERT (run_id, actor, event_type, payload) ON audit_events TO relay_executor"
    )


def downgrade() -> None:
    op.execute(
        "REVOKE INSERT (run_id, actor, event_type, payload) ON audit_events FROM relay_executor"
    )
    op.execute("REVOKE UPDATE (status, blocked_reason) ON cards FROM relay_executor")
    op.execute(
        "REVOKE INSERT (account_id, direction, amount_paise, rail, status, reference, "
        "counterparty, merchant, reverses_transaction_id, posted_at, created_at, updated_at), "
        "UPDATE (status, updated_at) ON transactions FROM relay_executor"
    )
    op.execute("ALTER TABLE agent_runs DROP COLUMN awaiting_proposal_id")
    op.execute("DROP TABLE escalations")
    op.execute("DROP TABLE approvals")
    op.execute("DROP TABLE action_proposals")
    op.execute("DROP TABLE tool_invocations")
    op.execute("DROP TABLE agent_runs")

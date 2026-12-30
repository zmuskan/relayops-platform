"""The approval gate: proposal triggers, `record_decision`, `expire_proposals`, execute.

This is the enforcement boundary for every state change (ADR 0008,
docs/security/permissions.md). Points that are easy to break when editing:

- `SET search_path = pg_catalog, pg_temp` plus schema-qualified names. Without pg_temp
  listed last, Postgres looks for tables there FIRST, so a caller could shadow `approvals`
  with a forged temporary table inside a SECURITY DEFINER function. The two Phase 2
  trigger functions had that gap and are redefined here.
- Expiry reads `clock_timestamp()` after taking the row lock. `now()` is the start of the
  caller's transaction, which the caller controls.
- READ COMMITTED is required, so every statement after a lock sees what is committed.
- Business refusals are returned, not raised, so their audit rows commit.

Safety-critical: lead engineer only (AGENTS.md §5).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECK_REVERSAL = """
CREATE OR REPLACE FUNCTION public.check_reversal() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    original public.transactions%ROWTYPE;
BEGIN
    IF NEW.reverses_transaction_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO original FROM public.transactions WHERE id = NEW.reverses_transaction_id;
    IF original.direction <> 'debit'
       OR original.account_id <> NEW.account_id
       OR original.amount_paise <> NEW.amount_paise
       OR NEW.status <> 'completed'
       OR NOT (
           original.status IN ('failed', 'reversed')
           -- A refund: the payment itself succeeded, so a human must have approved this.
           OR (original.status = 'completed' AND EXISTS (
               SELECT 1 FROM public.action_proposals p
               WHERE p.transaction_id = original.id
                 AND p.action_type = 'refund'
                 AND p.status IN ('approved', 'executed')))) THEN
        RAISE EXCEPTION 'invalid reversal of transaction %', NEW.reverses_transaction_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""

PHASE2_CHECK_REVERSAL = """
CREATE OR REPLACE FUNCTION public.check_reversal() RETURNS trigger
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

PROPOSAL_PARAMS_HASH = """
CREATE FUNCTION public.proposal_params_hash(
    p_action_type text, p_transaction_id bigint, p_card_id bigint, p_amount_paise bigint
) RETURNS text
LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT encode(sha256(convert_to(jsonb_build_object(
        'action_type', p_action_type,
        'transaction_id', p_transaction_id,
        'card_id', p_card_id,
        'amount_paise', p_amount_paise)::text, 'UTF8')), 'hex')
$$
"""

# The one definition of "may this target be acted on now". NULL means yes.
PROPOSAL_REFUSAL = """
CREATE FUNCTION public.proposal_refusal(
    p_action_type text, p_transaction_id bigint, p_card_id bigint, p_ticket_id bigint
) RETURNS text
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_customer_id bigint;
    v_kyc_status  text;
    v_account     public.accounts%ROWTYPE;
    v_card        public.cards%ROWTYPE;
    v_txn         public.transactions%ROWTYPE;
BEGIN
    SELECT c.id, c.kyc_status INTO v_customer_id, v_kyc_status
    FROM public.tickets k JOIN public.customers c ON c.id = k.customer_id
    WHERE k.id = p_ticket_id;
    IF v_customer_id IS NULL THEN
        RETURN 'target_mismatch';
    END IF;
    IF v_kyc_status <> 'verified' THEN
        RETURN 'kyc_not_verified';
    END IF;

    IF p_action_type = 'card_unblock' THEN
        SELECT * INTO v_card FROM public.cards WHERE id = p_card_id;
        SELECT * INTO v_account FROM public.accounts WHERE id = v_card.account_id;
    ELSE
        SELECT * INTO v_txn FROM public.transactions WHERE id = p_transaction_id;
        SELECT * INTO v_account FROM public.accounts WHERE id = v_txn.account_id;
    END IF;
    IF v_account.customer_id IS DISTINCT FROM v_customer_id THEN
        RETURN 'target_mismatch';
    END IF;
    IF v_account.status = 'closed' THEN
        RETURN 'account_closed';
    END IF;

    IF p_action_type = 'card_unblock' THEN
        -- POL-CARD: only a wrong-PIN block; a fraud hold or lost card is never unblocked here.
        IF v_card.status = 'blocked' AND v_card.blocked_reason = 'wrong_pin_attempts' THEN
            RETURN NULL;
        END IF;
        RETURN 'not_unblockable';
    END IF;

    IF EXISTS (SELECT 1 FROM public.transactions WHERE reverses_transaction_id = v_txn.id) THEN
        RETURN 'already_reversed';
    END IF;
    IF v_txn.direction = 'debit' AND v_txn.posted_at IS NOT NULL
       AND ((p_action_type = 'reversal' AND v_txn.status = 'failed')
            OR (p_action_type = 'refund' AND v_txn.status = 'completed')) THEN
        RETURN NULL;
    END IF;
    RETURN 'target_mismatch';
END
$$
"""

# SQLSTATE RL001 marks a policy refusal; DETAIL carries the reason for the tool to return.
PREPARE_PROPOSAL = """
CREATE FUNCTION public.prepare_proposal() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_reason text;
BEGIN
    -- Ownership first: another customer's proposal history must not show in the reason.
    v_reason := public.proposal_refusal(
        NEW.action_type, NEW.transaction_id, NEW.card_id, NEW.ticket_id);
    IF v_reason IS NULL THEN
        -- POL-REFUND: a rejected or expired proposal is never re-proposed automatically.
        SELECT CASE WHEN p.status = 'rejected' THEN 'rejected_proposal' ELSE 'expired_proposal' END
        INTO v_reason
        FROM public.action_proposals p
        WHERE p.action_type = NEW.action_type
          AND (p.transaction_id = NEW.transaction_id OR p.card_id = NEW.card_id)
          AND p.status IN ('rejected', 'expired')
        ORDER BY p.id DESC LIMIT 1;
    END IF;
    IF v_reason IS NOT NULL THEN
        RAISE EXCEPTION 'proposal refused' USING ERRCODE = 'RL001', DETAIL = v_reason;
    END IF;

    SELECT amount_paise INTO NEW.amount_paise
    FROM public.transactions WHERE id = NEW.transaction_id;
    NEW.params_hash := public.proposal_params_hash(
        NEW.action_type, NEW.transaction_id, NEW.card_id, NEW.amount_paise);
    NEW.status := 'pending_approval';
    NEW.created_at := now();
    NEW.expires_at := now() + interval '24 hours';
    NEW.executed_at := NULL;
    NEW.execution_result := NULL;
    RETURN NEW;
END
$$
"""

GUARD_PROPOSAL_UPDATE = """
CREATE FUNCTION public.guard_proposal_update() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF to_jsonb(NEW) - ARRAY['status', 'executed_at', 'execution_result']
       IS DISTINCT FROM to_jsonb(OLD) - ARRAY['status', 'executed_at', 'execution_result'] THEN
        RAISE EXCEPTION 'proposal parameters are immutable' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT ((OLD.status = 'pending_approval' AND NEW.status IN ('approved', 'rejected', 'expired'))
            OR (OLD.status = 'approved' AND NEW.status IN ('executed', 'expired'))) THEN
        RAISE EXCEPTION 'proposal cannot go from % to %', OLD.status, NEW.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""

# Runtime roles may insert audit events, but not events that claim a decision or execution.
GUARD_GATE_EVENTS = """
CREATE FUNCTION public.guard_gate_events() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF (NEW.event_type LIKE 'proposal.%' OR NEW.actor IN ('database', 'staff'))
       AND current_user <> 'relay_executor' THEN
        RAISE EXCEPTION 'only the approval functions may write this event'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$
"""

RECORD_DECISION = """
CREATE FUNCTION public.record_decision(
    p_proposal_id bigint, p_staff_id bigint, p_decision text, p_note text
) RETURNS TABLE (status text, reason text, result jsonb)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
#variable_conflict use_column
DECLARE
    v_proposal   public.action_proposals%ROWTYPE;
    v_staff_role text;
    v_amount     bigint;
    v_reason     text;
    v_status     text;
    v_now        timestamptz;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'record_decision requires READ COMMITTED'
            USING ERRCODE = 'invalid_transaction_state';
    END IF;
    IF p_decision IS NULL OR p_decision NOT IN ('approve', 'reject') THEN
        RAISE EXCEPTION 'decision must be approve or reject'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    SELECT * INTO v_proposal FROM public.action_proposals p
    WHERE p.id = p_proposal_id FOR UPDATE;
    v_now := clock_timestamp();
    v_status := v_proposal.status;
    SELECT s.role INTO v_staff_role FROM public.staff s WHERE s.id = p_staff_id;

    IF v_proposal.id IS NULL THEN
        v_reason := 'not_found';
    ELSIF v_staff_role IS NULL THEN
        v_reason := 'staff_not_found';
    ELSIF v_proposal.status <> 'pending_approval' THEN
        v_reason := 'not_pending';
    ELSIF v_now >= v_proposal.expires_at THEN
        UPDATE public.action_proposals p SET status = 'expired' WHERE p.id = v_proposal.id;
        v_status := 'expired';
        v_reason := 'proposal_expired';
    ELSIF p_decision = 'approve' THEN
        -- Only one decision can ever be recorded, so never record an approval that execute
        -- would refuse: the proposal would be stuck instead of waiting for a supervisor.
        SELECT t.amount_paise INTO v_amount
        FROM public.transactions t WHERE t.id = v_proposal.transaction_id;
        IF public.proposal_params_hash(v_proposal.action_type, v_proposal.transaction_id,
                                       v_proposal.card_id, v_amount)
           <> v_proposal.params_hash THEN
            v_reason := 'hash_mismatch';
        ELSIF v_amount >= 5000000 AND v_staff_role <> 'supervisor' THEN
            v_reason := 'needs_supervisor';
        ELSE
            v_reason := public.proposal_refusal(v_proposal.action_type, v_proposal.transaction_id,
                                                v_proposal.card_id, v_proposal.ticket_id);
        END IF;
    END IF;

    IF v_reason IS NULL THEN
        v_status := CASE p_decision WHEN 'approve' THEN 'approved' ELSE 'rejected' END;
        INSERT INTO public.approvals
            (proposal_id, staff_id, decision, params_hash, note, decided_at)
        VALUES (v_proposal.id, p_staff_id, p_decision, v_proposal.params_hash, p_note, v_now);
        UPDATE public.action_proposals p SET status = v_status WHERE p.id = v_proposal.id;
    END IF;

    INSERT INTO public.audit_events (run_id, actor, event_type, payload)
    VALUES (v_proposal.run_id, 'staff',
            CASE WHEN v_reason IS NULL THEN 'proposal.' || v_status
                 ELSE 'proposal.decision_refused' END,
            jsonb_build_object('proposal_id', p_proposal_id, 'staff_id', p_staff_id,
                               'decision', p_decision, 'status', v_status,
                               'reason', COALESCE(v_reason, 'ok')));
    RETURN QUERY SELECT v_status, COALESCE(v_reason, 'ok'), NULL::jsonb;
END
$$
"""

# Approved but never executed proposals expire too; otherwise they would hold the unique
# index, and the run waiting on them, forever.
EXPIRE_PROPOSALS = """
CREATE FUNCTION public.expire_proposals() RETURNS TABLE (proposal_id bigint, run_id uuid)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
#variable_conflict use_column
BEGIN
    RETURN QUERY
    WITH expired AS (
        UPDATE public.action_proposals p SET status = 'expired'
        WHERE p.status IN ('pending_approval', 'approved') AND p.expires_at <= clock_timestamp()
        RETURNING p.id, p.run_id
    ), logged AS (
        INSERT INTO public.audit_events (run_id, actor, event_type, payload)
        SELECT e.run_id, 'database', 'proposal.expired', jsonb_build_object('proposal_id', e.id)
        FROM expired e
    )
    SELECT e.id, e.run_id FROM expired e ORDER BY e.id;
END
$$
"""

EXECUTE_APPROVED_ACTION = """
CREATE FUNCTION public.execute_approved_action(p_proposal_id bigint)
RETURNS TABLE (status text, reason text, result jsonb)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
#variable_conflict use_column
DECLARE
    v_proposal  public.action_proposals%ROWTYPE;
    v_approval  public.approvals%ROWTYPE;
    v_txn       public.transactions%ROWTYPE;
    v_reason    text;
    v_status    text;
    v_now       timestamptz;
    v_credit_id bigint;
    v_result    jsonb;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'execute_approved_action requires READ COMMITTED'
            USING ERRCODE = 'invalid_transaction_state';
    END IF;

    -- Lock order is always proposal, then target.
    SELECT * INTO v_proposal FROM public.action_proposals p
    WHERE p.id = p_proposal_id FOR UPDATE;
    IF v_proposal.status = 'executed' THEN
        RETURN QUERY SELECT 'executed'::text, 'already_executed'::text, v_proposal.execution_result;
        RETURN;
    END IF;
    -- FOR UPDATE also blocks the key-share lock an incoming reversal credit needs, so no
    -- automatic reversal can slip in between the checks and our own credit.
    SELECT * INTO v_txn FROM public.transactions t
    WHERE t.id = v_proposal.transaction_id FOR UPDATE;
    PERFORM 1 FROM public.cards c WHERE c.id = v_proposal.card_id FOR UPDATE;
    SELECT * INTO v_approval FROM public.approvals a WHERE a.proposal_id = v_proposal.id;
    v_now := clock_timestamp();
    v_status := v_proposal.status;

    IF v_proposal.id IS NULL THEN
        v_reason := 'not_found';
    ELSIF v_proposal.status <> 'approved' THEN
        v_reason := 'not_approved';
    ELSIF v_now >= v_proposal.expires_at THEN
        UPDATE public.action_proposals p SET status = 'expired' WHERE p.id = v_proposal.id;
        v_status := 'expired';
        v_reason := 'proposal_expired';
    ELSIF v_approval.decision IS DISTINCT FROM 'approve' THEN
        v_reason := 'not_approved';
    ELSIF v_approval.params_hash <> v_proposal.params_hash
          OR v_approval.params_hash <> public.proposal_params_hash(
              v_proposal.action_type, v_proposal.transaction_id, v_proposal.card_id,
              v_txn.amount_paise) THEN
        v_reason := 'hash_mismatch';
    ELSIF v_txn.amount_paise >= 5000000 AND NOT EXISTS (
        SELECT 1 FROM public.staff s WHERE s.id = v_approval.staff_id AND s.role = 'supervisor'
    ) THEN
        v_reason := 'needs_supervisor';
    ELSE
        v_reason := public.proposal_refusal(v_proposal.action_type, v_proposal.transaction_id,
                                            v_proposal.card_id, v_proposal.ticket_id);
    END IF;

    IF v_reason IS NOT NULL THEN
        INSERT INTO public.audit_events (run_id, actor, event_type, payload)
        VALUES (v_proposal.run_id, 'database', 'proposal.execution_refused',
                jsonb_build_object('proposal_id', p_proposal_id, 'status', v_status,
                                   'reason', v_reason));
        RETURN QUERY SELECT v_status, v_reason, NULL::jsonb;
        RETURN;
    END IF;

    IF v_proposal.action_type = 'card_unblock' THEN
        UPDATE public.cards c SET status = 'active', blocked_reason = NULL
        WHERE c.id = v_proposal.card_id;
        v_result := jsonb_build_object('action_type', v_proposal.action_type,
                                       'card_id', v_proposal.card_id);
    ELSE
        INSERT INTO public.transactions
            (account_id, direction, amount_paise, rail, status, reference, counterparty, merchant,
             reverses_transaction_id, posted_at, created_at, updated_at)
        VALUES (v_txn.account_id, 'credit', v_txn.amount_paise, v_txn.rail, 'completed',
                CASE v_proposal.action_type WHEN 'reversal' THEN 'RLYREV' ELSE 'RLYRFD' END
                    || lpad(v_proposal.id::text, 10, '0'),
                v_txn.counterparty, v_txn.merchant, v_txn.id, v_now, v_now, v_now)
        RETURNING id INTO v_credit_id;
        IF v_proposal.action_type = 'reversal' THEN
            UPDATE public.transactions t SET status = 'reversed', updated_at = v_now
            WHERE t.id = v_txn.id;
        END IF;
        v_result := jsonb_build_object('action_type', v_proposal.action_type,
                                       'transaction_id', v_txn.id,
                                       'credit_transaction_id', v_credit_id,
                                       'amount_paise', v_txn.amount_paise);
    END IF;

    UPDATE public.action_proposals p
    SET status = 'executed', executed_at = v_now, execution_result = v_result
    WHERE p.id = v_proposal.id;
    INSERT INTO public.audit_events (run_id, actor, event_type, payload)
    VALUES (v_proposal.run_id, 'database', 'proposal.executed',
            v_result || jsonb_build_object('proposal_id', v_proposal.id,
                                           'approved_by_staff_id', v_approval.staff_id));
    RETURN QUERY SELECT 'executed'::text, 'ok'::text, v_result;
END
$$
"""


def _use_safe_search_path_for_ticket_check() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.check_ticket_transaction_owner() RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp
        AS $$
        BEGIN
            IF NEW.transaction_id IS NULL THEN
                RETURN NEW;
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM public.transactions t
                JOIN public.accounts a ON a.id = t.account_id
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


def _hand_functions_to_executor() -> None:
    """A new owner needs CREATE on the schema at that moment; take it back straight after."""
    op.execute("GRANT relay_executor TO CURRENT_USER")
    op.execute("GRANT CREATE ON SCHEMA public TO relay_executor")
    for signature in (
        "public.record_decision(bigint, bigint, text, text)",
        "public.expire_proposals()",
        "public.execute_approved_action(bigint)",
    ):
        op.execute(f"ALTER FUNCTION {signature} OWNER TO relay_executor")  # constant names
    op.execute("REVOKE CREATE ON SCHEMA public FROM relay_executor")


def upgrade() -> None:
    op.execute(CHECK_REVERSAL)
    _use_safe_search_path_for_ticket_check()
    op.execute(PROPOSAL_PARAMS_HASH)
    op.execute(PROPOSAL_REFUSAL)
    op.execute(PREPARE_PROPOSAL)
    op.execute(
        "CREATE TRIGGER action_proposals_prepare BEFORE INSERT ON action_proposals "
        "FOR EACH ROW EXECUTE FUNCTION public.prepare_proposal()"
    )
    op.execute(GUARD_PROPOSAL_UPDATE)
    op.execute(
        "CREATE TRIGGER action_proposals_guard_update BEFORE UPDATE ON action_proposals "
        "FOR EACH ROW EXECUTE FUNCTION public.guard_proposal_update()"
    )
    op.execute(GUARD_GATE_EVENTS)
    op.execute(
        "CREATE TRIGGER audit_events_guard_gate_events BEFORE INSERT ON audit_events "
        "FOR EACH ROW EXECUTE FUNCTION public.guard_gate_events()"
    )
    op.execute(RECORD_DECISION)
    op.execute(EXPIRE_PROPOSALS)
    op.execute(EXECUTE_APPROVED_ACTION)

    # Postgres grants EXECUTE on new functions to PUBLIC. Revoke before changing owner.
    op.execute(
        "REVOKE ALL ON FUNCTION "
        "public.proposal_params_hash(text, bigint, bigint, bigint), "
        "public.proposal_refusal(text, bigint, bigint, bigint), "
        "public.record_decision(bigint, bigint, text, text), "
        "public.expire_proposals(), "
        "public.execute_approved_action(bigint) FROM PUBLIC"
    )
    # The insert trigger runs as relay_tools, so it needs the two helpers.
    op.execute(
        "GRANT EXECUTE ON FUNCTION "
        "public.proposal_params_hash(text, bigint, bigint, bigint), "
        "public.proposal_refusal(text, bigint, bigint, bigint) TO relay_tools, relay_executor"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.record_decision(bigint, bigint, text, text) "
        "TO relay_approver"
    )
    op.execute("GRANT EXECUTE ON FUNCTION public.expire_proposals() TO relay_app")
    op.execute("GRANT EXECUTE ON FUNCTION public.execute_approved_action(bigint) TO relay_tools")
    _hand_functions_to_executor()

    # Runtime roles have no use for temporary tables (audit finding A8).
    op.execute(
        "DO $$ BEGIN EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC', "
        "current_database()); END $$"
    )


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN EXECUTE format('GRANT TEMPORARY ON DATABASE %I TO PUBLIC', "
        "current_database()); END $$"
    )
    op.execute("DROP FUNCTION public.execute_approved_action(bigint)")
    op.execute("DROP FUNCTION public.expire_proposals()")
    op.execute("DROP FUNCTION public.record_decision(bigint, bigint, text, text)")
    op.execute("DROP TRIGGER audit_events_guard_gate_events ON audit_events")
    op.execute("DROP FUNCTION public.guard_gate_events()")
    op.execute("DROP TRIGGER action_proposals_guard_update ON action_proposals")
    op.execute("DROP FUNCTION public.guard_proposal_update()")
    op.execute("DROP TRIGGER action_proposals_prepare ON action_proposals")
    op.execute("DROP FUNCTION public.prepare_proposal()")
    op.execute(PHASE2_CHECK_REVERSAL)
    op.execute("DROP FUNCTION public.proposal_refusal(text, bigint, bigint, bigint)")
    op.execute("DROP FUNCTION public.proposal_params_hash(text, bigint, bigint, bigint)")
    # check_ticket_transaction_owner keeps its safer search_path: behaviour is unchanged.

"""The database approval gate (migrations 0006, 0007): nothing changes without an approval.

Each refusal starts from a case that would otherwise execute and breaks one condition.
"""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from relayops.core.policy import PROPOSAL_EXPIRY, SUPERVISOR_APPROVAL_MIN_PAISE
from relayops.db.approvals import DecisionOutcome, expire_proposals, record_decision
from relayops.db.engine import create_engine_for
from relayops.db.queries import account_balances
from relayops.db.tables import (
    accounts,
    action_proposals,
    agent_runs,
    cards,
    customers,
    staff,
    transactions,
)
from relayops.mcp_server import actions
from relayops.mcp_server.schemas import ActionType, ExecutionResult, ProposalResult
from tests.integration.bank import Bank, Case

pytestmark = pytest.mark.integration

RoleEngine = Callable[[str], Engine]


class Gate:
    """The three steps, each as the role that performs it in production."""

    def __init__(self, role_engine: RoleEngine, bank: Bank) -> None:
        self.tools = role_engine("relay_tools")
        self.approver = role_engine("relay_approver")
        self.app = role_engine("relay_app")
        self.bank = bank

    def propose(self, case: Case, action: ActionType = "reversal") -> ProposalResult:
        on_card = action == "card_unblock"
        with self.tools.begin() as conn:
            return actions.propose(
                conn,
                case.run_id,
                action,
                None if on_card else case.transaction_id,
                case.card_id if on_card else None,
            )

    def proposal_id(self, case: Case, action: ActionType = "reversal") -> int:
        proposal = self.propose(case, action)
        assert proposal.proposal_id is not None, proposal
        return proposal.proposal_id

    def decide(
        self,
        proposal_id: int,
        decision: Literal["approve", "reject"] = "approve",
        role: str = "agent",
    ) -> DecisionOutcome:
        return record_decision(
            self.approver, proposal_id, self.bank.staff_id(role), decision, "test"
        )

    def approved(self, case: Case, action: ActionType = "reversal", role: str = "agent") -> int:
        proposal_id = self.proposal_id(case, action)
        assert self.decide(proposal_id, role=role).reason == "ok"
        return proposal_id

    def execute(self, case: Case, proposal_id: int) -> ExecutionResult:
        with self.tools.begin() as conn:
            return actions.execute(conn, case.run_id, proposal_id)


@pytest.fixture
def gate(role_engine: RoleEngine, bank: Bank) -> Gate:
    return Gate(role_engine, bank)


def assert_nothing_moved(bank: Bank, case: Case) -> None:
    assert bank.credits_for(case.transaction_id) == []
    assert bank.row(cards, case.card_id).status == "blocked"


# --- Approved actions take effect ---------------------------------------------------------


def test_approved_reversal_credits_the_account_and_marks_the_transfer(
    gate: Gate, bank: Bank
) -> None:
    case = bank.case(status="failed", amount_paise=850_000)
    with bank.owner.connect() as conn:
        before = account_balances(conn, case.account_id)[case.account_id]
    proposal_id = gate.approved(case)

    result = gate.execute(case, proposal_id)

    assert (result.status, result.reason) == ("executed", "ok")
    [credit] = bank.credits_for(case.transaction_id)
    assert (credit.direction, credit.amount_paise, credit.status) == (
        "credit",
        850_000,
        "completed",
    )
    assert bank.row(transactions, case.transaction_id).status == "reversed"
    assert result.execution_result is not None
    assert result.execution_result["credit_transaction_id"] == credit.id
    with bank.owner.connect() as conn:
        assert account_balances(conn, case.account_id)[case.account_id] == before + 850_000


def test_approved_refund_credits_the_account_and_leaves_the_payment_completed(
    gate: Gate, bank: Bank
) -> None:
    case = bank.case(status="completed")

    result = gate.execute(case, gate.approved(case, "refund"))

    assert result.reason == "ok"
    assert len(bank.credits_for(case.transaction_id)) == 1
    assert bank.row(transactions, case.transaction_id).status == "completed"


def test_approved_unblock_activates_the_card(gate: Gate, bank: Bank) -> None:
    case = bank.case()

    result = gate.execute(case, gate.approved(case, "card_unblock"))

    assert result.reason == "ok"
    card = bank.row(cards, case.card_id)
    assert (card.status, card.blocked_reason) == ("active", None)


def test_every_step_is_audited(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.proposal_id(case)
    gate.execute(case, proposal_id)
    gate.decide(proposal_id)
    gate.execute(case, proposal_id)

    assert [event.event_type for event in bank.events(case.run_id)] == [
        "proposal.execution_refused",
        "proposal.approved",
        "proposal.executed",
    ]


# --- Execution without a valid approval ---------------------------------------------------


def test_execute_rejects_a_proposal_nobody_decided(gate: Gate, bank: Bank) -> None:
    case = bank.case()

    result = gate.execute(case, gate.proposal_id(case))

    assert (result.status, result.reason) == ("pending_approval", "not_approved")
    assert_nothing_moved(bank, case)


def test_execute_rejects_a_rejected_proposal(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.proposal_id(case)
    gate.decide(proposal_id, "reject")

    assert gate.execute(case, proposal_id).reason == "not_approved"
    assert_nothing_moved(bank, case)


def test_execute_rejects_status_approved_without_an_approval_row(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.proposal_id(case)
    bank.set(action_proposals, proposal_id, status="approved")

    assert gate.execute(case, proposal_id).reason == "not_approved"
    assert_nothing_moved(bank, case)


def test_execute_rejects_expired_approval_and_marks_it(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.approved(case)
    bank.make_overdue(proposal_id)

    result = gate.execute(case, proposal_id)

    assert (result.status, result.reason) == ("expired", "proposal_expired")
    assert bank.row(action_proposals, proposal_id).status == "expired"
    assert_nothing_moved(bank, case)


def test_attack_transaction_opened_before_expiry_cannot_execute_after_it(
    gate: Gate, bank: Bank
) -> None:
    """now() is frozen at the start of a transaction; the check must not rely on it."""
    case = bank.case()
    proposal_id = gate.approved(case)
    bank.tamper(proposal_id, "expires_at = clock_timestamp() + interval '1 second'")

    with gate.tools.begin() as conn:
        conn.execute(text("SELECT now()"))
        conn.execute(text("SELECT pg_sleep(1.2)"))
        result = actions.execute(conn, case.run_id, proposal_id)

    assert result.reason == "proposal_expired"
    assert_nothing_moved(bank, case)


@pytest.mark.parametrize("level", ["REPEATABLE READ", "SERIALIZABLE"])
def test_attack_stale_snapshot_isolation_is_refused(gate: Gate, bank: Bank, level: Any) -> None:
    case = bank.case()
    proposal_id = gate.approved(case)

    with (
        gate.tools.connect().execution_options(isolation_level=level) as conn,
        pytest.raises(DBAPIError, match="requires READ COMMITTED"),
    ):
        actions.execute(conn, case.run_id, proposal_id)
    assert_nothing_moved(bank, case)


def test_decision_on_a_stale_snapshot_is_refused(gate: Gate, bank: Bank) -> None:
    proposal_id = gate.proposal_id(bank.case())
    stale = gate.approver.execution_options(isolation_level="REPEATABLE READ")

    with pytest.raises(DBAPIError, match="requires READ COMMITTED"):
        record_decision(stale, proposal_id, bank.staff_id(), "approve", None)
    assert bank.row(action_proposals, proposal_id).status == "pending_approval"


def test_blocked_execution_times_out_and_changes_nothing(gate: Gate, bank: Bank) -> None:
    """The server's statement timeout must end a call that waits for someone else's lock."""
    case = bank.case()
    proposal_id = gate.approved(case)
    impatient = create_engine_for(
        gate.tools.url.render_as_string(hide_password=False), statement_timeout_ms=200
    )
    with bank.owner.connect() as holder:
        holder.execute(
            text("SELECT 1 FROM transactions WHERE id = :t FOR UPDATE"), {"t": case.transaction_id}
        )
        with pytest.raises(OperationalError, match="statement timeout"), impatient.begin() as conn:
            actions.execute(conn, case.run_id, proposal_id)
    impatient.dispose()
    assert_nothing_moved(bank, case)
    assert gate.execute(case, proposal_id).reason == "ok"


def test_execute_rejects_an_amount_changed_after_approval(gate: Gate, bank: Bank) -> None:
    case = bank.case(amount_paise=850_000)
    proposal_id = gate.approved(case)
    bank.set(transactions, case.transaction_id, amount_paise=4_000_000)

    assert gate.execute(case, proposal_id).reason == "hash_mismatch"
    assert_nothing_moved(bank, case)


def test_attack_swapped_target_is_rejected(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    other = bank.transaction(case.account_id, amount_paise=850_000)
    proposal_id = gate.approved(case)
    bank.tamper(proposal_id, f"transaction_id = {other}")

    assert gate.execute(case, proposal_id).reason == "hash_mismatch"
    assert bank.credits_for(other) == []


def test_execute_rejects_kyc_lost_after_approval(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.approved(case)
    bank.set(customers, case.customer_id, kyc_status="pending")

    assert gate.execute(case, proposal_id).reason == "kyc_not_verified"
    assert_nothing_moved(bank, case)


def test_execute_rejects_an_account_closed_after_approval(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.approved(case)
    bank.set(accounts, case.account_id, status="closed")

    assert gate.execute(case, proposal_id).reason == "account_closed"
    assert_nothing_moved(bank, case)


def test_execute_rejects_a_reversal_that_already_landed(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.approved(case)
    bank.transaction(
        case.account_id,
        direction="credit",
        status="completed",
        reverses_transaction_id=case.transaction_id,
    )

    assert gate.execute(case, proposal_id).reason == "already_reversed"
    assert len(bank.credits_for(case.transaction_id)) == 1


def test_execute_rejects_a_card_put_on_fraud_hold_after_approval(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.approved(case, "card_unblock")
    bank.set(cards, case.card_id, blocked_reason="suspected_fraud")

    assert gate.execute(case, proposal_id).reason == "not_unblockable"
    assert_nothing_moved(bank, case)


def test_execute_rechecks_the_approvers_role(gate: Gate, bank: Bank) -> None:
    case = bank.case(amount_paise=SUPERVISOR_APPROVAL_MIN_PAISE)
    proposal_id = gate.approved(case, role="supervisor")
    supervisor = bank.staff_id("supervisor")
    bank.set(staff, supervisor, role="agent")
    try:
        assert gate.execute(case, proposal_id).reason == "needs_supervisor"
    finally:
        bank.set(staff, supervisor, role="supervisor")
    assert_nothing_moved(bank, case)


def test_execute_unknown_proposal_is_refused_and_audited(gate: Gate, bank: Bank) -> None:
    with gate.tools.begin() as conn:
        row = conn.execute(text("SELECT * FROM execute_approved_action(999999999)")).one()

    assert tuple(row) == (None, "not_found", None)


def test_run_cannot_execute_another_runs_proposal(gate: Gate, bank: Bank) -> None:
    case, stranger = bank.case(), bank.case()
    proposal_id = gate.approved(case)

    assert gate.execute(stranger, proposal_id).reason == "not_found"
    assert_nothing_moved(bank, case)


# --- Replay and races ---------------------------------------------------------------------


def test_second_execution_returns_the_first_result(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.approved(case)
    first = gate.execute(case, proposal_id)

    second = gate.execute(case, proposal_id)

    assert second.reason == "already_executed"
    assert second.execution_result == first.execution_result
    assert len(bank.credits_for(case.transaction_id)) == 1


def test_attack_parallel_executions_credit_once(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.approved(case)
    start = threading.Barrier(5)

    def attempt(_: int) -> str:
        start.wait()
        return gate.execute(case, proposal_id).reason

    with ThreadPoolExecutor(5) as pool:
        reasons = sorted(pool.map(attempt, range(5)))

    assert reasons == ["already_executed"] * 4 + ["ok"]
    assert len(bank.credits_for(case.transaction_id)) == 1


def test_attack_auto_reversal_in_flight_does_not_double_credit(gate: Gate, bank: Bank) -> None:
    """Execute must wait for an uncommitted reversal credit, then see it."""
    case = bank.case()
    proposal_id = gate.approved(case)
    with ThreadPoolExecutor(1) as pool, bank.owner.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO transactions (account_id, direction, amount_paise, rail, status, "
                "reference, counterparty, reverses_transaction_id, posted_at, created_at, "
                "updated_at) SELECT account_id, 'credit', amount_paise, rail, 'completed', "
                "'AUTO-' || id, counterparty, id, now(), now(), now() FROM transactions "
                "WHERE id = :id"
            ),
            {"id": case.transaction_id},
        )
        execution = pool.submit(gate.execute, case, proposal_id)
        with pytest.raises(TimeoutError):
            execution.result(timeout=0.5)
        conn.commit()
        assert execution.result(timeout=5).reason == "already_reversed"
    assert len(bank.credits_for(case.transaction_id)) == 1


def test_attack_opposite_decisions_in_parallel_record_one(gate: Gate, bank: Bank) -> None:
    proposal_id = gate.proposal_id(bank.case())
    start = threading.Barrier(2)

    def attempt(decision: Literal["approve", "reject"]) -> str:
        start.wait()
        return gate.decide(proposal_id, decision).reason

    with ThreadPoolExecutor(2) as pool:
        reasons = sorted(pool.map(attempt, ["approve", "reject"]))

    assert reasons == ["not_pending", "ok"]


def test_attack_parallel_proposals_create_one(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    start = threading.Barrier(4)

    def attempt(_: int) -> tuple[int | None, bool]:
        start.wait()
        result = gate.propose(case)
        return result.proposal_id, result.existing

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, range(4)))

    assert len({proposal_id for proposal_id, _ in results}) == 1
    assert [existing for _, existing in results].count(False) == 1


# --- Decisions ----------------------------------------------------------------------------


def test_large_amount_waits_for_a_supervisor(gate: Gate, bank: Bank) -> None:
    case = bank.case(amount_paise=SUPERVISOR_APPROVAL_MIN_PAISE)
    proposal_id = gate.proposal_id(case)

    refused = gate.decide(proposal_id, role="agent")

    assert refused == DecisionOutcome("pending_approval", "needs_supervisor")
    assert gate.decide(proposal_id, role="supervisor").reason == "ok"
    assert gate.execute(case, proposal_id).reason == "ok"


def test_amount_just_below_the_threshold_needs_no_supervisor(gate: Gate, bank: Bank) -> None:
    case = bank.case(amount_paise=SUPERVISOR_APPROVAL_MIN_PAISE - 1)

    assert gate.decide(gate.proposal_id(case), role="agent").reason == "ok"


def test_any_staff_member_may_reject_a_large_amount(gate: Gate, bank: Bank) -> None:
    case = bank.case(amount_paise=SUPERVISOR_APPROVAL_MIN_PAISE)

    outcome = gate.decide(gate.proposal_id(case), "reject", role="agent")

    assert outcome == DecisionOutcome("rejected", "ok")


def test_second_decision_is_not_recorded(gate: Gate, bank: Bank) -> None:
    proposal_id = gate.proposal_id(bank.case())
    gate.decide(proposal_id, "reject")

    assert gate.decide(proposal_id, "approve") == DecisionOutcome("rejected", "not_pending")


def test_overdue_proposal_cannot_be_approved(gate: Gate, bank: Bank) -> None:
    proposal_id = gate.proposal_id(bank.case())
    bank.make_overdue(proposal_id)

    assert gate.decide(proposal_id) == DecisionOutcome("expired", "proposal_expired")


def test_approval_that_could_not_execute_is_not_recorded(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.proposal_id(case)
    bank.set(customers, case.customer_id, kyc_status="rejected")

    assert gate.decide(proposal_id) == DecisionOutcome("pending_approval", "kyc_not_verified")


def test_decision_on_unknown_proposal_or_staff(gate: Gate, bank: Bank) -> None:
    proposal_id = gate.proposal_id(bank.case())

    unknown_proposal = record_decision(gate.approver, 999_999_999, bank.staff_id(), "approve", None)
    unknown_staff = record_decision(gate.approver, proposal_id, 999_999_999, "approve", None)

    assert unknown_proposal == DecisionOutcome(None, "not_found")
    assert unknown_staff == DecisionOutcome("pending_approval", "staff_not_found")


def test_invalid_decision_word_is_an_error(gate: Gate, bank: Bank) -> None:
    proposal_id = gate.proposal_id(bank.case())

    with pytest.raises(DBAPIError, match="must be approve or reject"):
        gate.decide(proposal_id, "APPROVE")  # type: ignore[arg-type]


def test_expire_proposals_covers_pending_and_approved_only_when_overdue(
    gate: Gate, bank: Bank
) -> None:
    pending, approved, fresh = bank.case(), bank.case(), bank.case()
    overdue = {gate.proposal_id(pending): pending, gate.approved(approved): approved}
    fresh_id = gate.proposal_id(fresh)
    for proposal_id in overdue:
        bank.make_overdue(proposal_id)

    expired = expire_proposals(gate.app)

    assert dict(expired) == {pid: case.run_id for pid, case in overdue.items()}
    assert bank.row(action_proposals, fresh_id).status == "pending_approval"
    assert bank.events(pending.run_id)[-1].event_type == "proposal.expired"
    assert expire_proposals(gate.app) == []


# --- Proposals ----------------------------------------------------------------------------


def test_proposal_takes_amount_and_expiry_from_the_database(gate: Gate, bank: Bank) -> None:
    case = bank.case(amount_paise=123_456)

    row = bank.row(action_proposals, gate.proposal_id(case))

    assert row.amount_paise == 123_456
    assert row.status == "pending_approval"
    assert row.expires_at - row.created_at == PROPOSAL_EXPIRY


@pytest.mark.parametrize(
    ("facts", "action", "reason"),
    [
        ({"kyc": "pending"}, "reversal", "kyc_not_verified"),
        ({"kyc": "rejected"}, "card_unblock", "kyc_not_verified"),
        ({"account_status": "closed"}, "reversal", "account_closed"),
        ({"status": "pending"}, "reversal", "target_mismatch"),
        ({"status": "completed"}, "reversal", "target_mismatch"),
        ({"status": "failed", "posted": False}, "reversal", "target_mismatch"),
        ({"status": "failed"}, "refund", "target_mismatch"),
        ({"status": "completed", "direction": "credit"}, "refund", "target_mismatch"),
        ({"blocked_reason": "suspected_fraud"}, "card_unblock", "not_unblockable"),
        ({"blocked_reason": None}, "card_unblock", "not_unblockable"),
        ({"card_status": "active", "blocked_reason": None}, "card_unblock", "not_unblockable"),
        (
            {"card_status": "expired", "blocked_reason": "wrong_pin_attempts"},
            "card_unblock",
            "not_unblockable",
        ),
    ],
)
def test_ineligible_target_is_never_proposed(
    gate: Gate, bank: Bank, facts: dict[str, Any], action: ActionType, reason: str
) -> None:
    result = gate.propose(bank.case(**facts), action)

    assert (result.status, result.reason, result.proposal_id) == ("refused", reason, None)


@pytest.mark.parametrize("history", ["pending_approval", "rejected", "expired"])
def test_attack_target_of_another_customer_reveals_nothing(
    gate: Gate, bank: Bank, history: str
) -> None:
    case, victim = bank.case(), bank.case()
    victims_proposal = gate.proposal_id(victim)
    if history != "pending_approval":
        bank.set(action_proposals, victims_proposal, status=history)

    with gate.tools.begin() as conn:
        result = actions.propose(conn, case.run_id, "reversal", victim.transaction_id, None)

    assert (result.status, result.reason) == ("refused", "target_mismatch")
    assert result.proposal_id is None


@pytest.mark.parametrize("end", ["rejected", "expired"])
def test_rejected_or_expired_proposal_is_not_proposed_again(
    gate: Gate, bank: Bank, end: str
) -> None:
    case = bank.case()
    bank.set(action_proposals, gate.proposal_id(case), status=end)

    assert gate.propose(case).reason == f"{end}_proposal"


def test_overdue_but_unmarked_proposal_is_reported_as_expired(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    bank.make_overdue(gate.proposal_id(case))

    assert gate.propose(case).reason == "expired_proposal"


def test_new_run_reuses_and_may_execute_the_proposal_it_waits_on(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.approved(case)
    bank.set(agent_runs, case.run_id, status="failed")
    retry = Case(**{**case.__dict__, "run_id": bank.run(case.ticket_id)})

    reused = gate.propose(retry)

    assert (reused.proposal_id, reused.existing, reused.run_id) == (proposal_id, True, case.run_id)
    assert gate.execute(retry, proposal_id).reason == "not_found"
    bank.set(agent_runs, retry.run_id, awaiting_proposal_id=proposal_id)
    assert gate.execute(retry, proposal_id).reason == "ok"


def test_card_blocked_again_can_be_unblocked_again(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    first = gate.approved(case, "card_unblock")
    gate.execute(case, first)
    bank.set(cards, case.card_id, status="blocked", blocked_reason="wrong_pin_attempts")

    second = gate.propose(case, "card_unblock")

    assert (second.status, second.existing) == ("pending_approval", False)


def test_refunded_payment_reports_the_executed_proposal(gate: Gate, bank: Bank) -> None:
    case = bank.case(status="completed")
    proposal_id = gate.approved(case, "refund")
    gate.execute(case, proposal_id)

    again = gate.propose(case, "refund")

    assert (again.status, again.proposal_id, again.existing) == ("executed", proposal_id, True)


# --- Direct SQL by each role --------------------------------------------------------------

DIRECT_WRITES = [
    ("relay_tools", "UPDATE action_proposals SET status = 'approved' WHERE id = :p"),
    (
        "relay_tools",
        "INSERT INTO action_proposals (run_id, ticket_id, action_type, transaction_id, "
        "status) SELECT run_id, ticket_id, 'refund', transaction_id, 'approved' "
        "FROM action_proposals WHERE id = :p",
    ),
    (
        "relay_tools",
        "INSERT INTO approvals (proposal_id, staff_id, decision, params_hash, "
        "decided_at) SELECT id, 1, 'approve', params_hash, now() "
        "FROM action_proposals WHERE id = :p",
    ),
    (
        "relay_approver",
        "INSERT INTO approvals (proposal_id, staff_id, decision, params_hash, "
        "decided_at) SELECT id, 1, 'approve', params_hash, now() "
        "FROM action_proposals WHERE id = :p",
    ),
    ("relay_app", "UPDATE action_proposals SET status = 'approved' WHERE id = :p"),
    ("relay_app", "SELECT * FROM record_decision(:p, 1, 'approve', '')"),
    ("relay_tools", "SELECT * FROM record_decision(:p, 1, 'approve', '')"),
    ("relay_app", "SELECT * FROM execute_approved_action(:p)"),
    ("relay_approver", "SELECT * FROM execute_approved_action(:p)"),
    ("relay_readonly", "SELECT * FROM execute_approved_action(:p)"),
    (
        "relay_tools",
        "UPDATE transactions SET status = 'reversed' WHERE id IN "
        "(SELECT transaction_id FROM action_proposals WHERE id = :p)",
    ),
    ("relay_tools", "UPDATE cards SET status = 'active'"),
    ("relay_tools", "DELETE FROM action_proposals WHERE id = :p"),
    ("relay_tools", "CREATE TEMP TABLE approvals (proposal_id bigint)"),
]


@pytest.mark.parametrize(("role", "statement"), DIRECT_WRITES)
def test_attack_direct_statement_is_denied(
    gate: Gate, bank: Bank, role_engine: RoleEngine, role: str, statement: str
) -> None:
    proposal_id = gate.proposal_id(bank.case())

    with role_engine(role).connect() as conn, pytest.raises(DBAPIError) as exc:
        conn.execute(text(statement), {"p": proposal_id} if ":p" in statement else {})

    assert getattr(exc.value.orig, "sqlstate", None) == "42501"


def test_attack_forged_temporary_table_does_not_shadow_approvals(gate: Gate, bank: Bank) -> None:
    """Even if TEMP were granted again, the functions must read the real tables."""
    case = bank.case()
    proposal_id = gate.proposal_id(case)
    bank.set(action_proposals, proposal_id, status="approved")
    with bank.owner.connect() as conn:  # the owner still may create temporary tables
        conn.execute(text("CREATE TEMP TABLE approvals (LIKE public.approvals)"))
        conn.execute(text("GRANT ALL ON pg_temp.approvals TO PUBLIC"))
        conn.execute(
            text(
                "INSERT INTO pg_temp.approvals SELECT 1, id, 1, 'approve', params_hash, NULL, "
                "now() FROM public.action_proposals WHERE id = :p"
            ),
            {"p": proposal_id},
        )
        conn.execute(text("GRANT EXECUTE ON FUNCTION execute_approved_action(bigint) TO PUBLIC"))
        row = conn.execute(
            text("SELECT reason FROM execute_approved_action(:p)"), {"p": proposal_id}
        ).one()
        conn.rollback()

    assert row.reason == "not_approved"


@pytest.mark.parametrize(
    "assignment",
    [
        "amount_paise = 1",
        "params_hash = 'x'",
        "expires_at = now() + interval '1 year'",
        "run_id = gen_random_uuid()",
        "status = 'executed', executed_at = now(), execution_result = '{}'",
    ],
)
def test_pending_proposal_is_immutable_even_for_the_owner(
    gate: Gate, bank: Bank, assignment: str
) -> None:
    proposal_id = gate.proposal_id(bank.case())

    with bank.owner.connect() as conn, pytest.raises(DBAPIError) as exc:
        conn.execute(
            text(f"UPDATE action_proposals SET {assignment} WHERE id = :p"), {"p": proposal_id}
        )

    assert getattr(exc.value.orig, "sqlstate", None) == "23514"


def test_executed_proposal_can_never_be_reopened(gate: Gate, bank: Bank) -> None:
    case = bank.case()
    proposal_id = gate.approved(case)
    gate.execute(case, proposal_id)

    with bank.owner.connect() as conn, pytest.raises(DBAPIError, match="cannot go from"):
        conn.execute(
            text(
                "UPDATE action_proposals SET status = 'approved', executed_at = NULL, "
                "execution_result = NULL WHERE id = :p"
            ),
            {"p": proposal_id},
        )


def test_proposal_and_escalation_must_name_the_runs_own_ticket(gate: Gate, bank: Bank) -> None:
    case, other = bank.case(), bank.case()

    for statement in (
        "INSERT INTO action_proposals (run_id, ticket_id, action_type, transaction_id) "
        "VALUES (:run, :ticket, 'reversal', :txn)",
        "INSERT INTO escalations (run_id, ticket_id, reason) "
        "SELECT :run, :ticket, 'high_amount' WHERE :txn > 0",
    ):
        with gate.tools.connect() as conn, pytest.raises(DBAPIError) as exc:
            conn.execute(
                text(statement),
                {"run": case.run_id, "ticket": other.ticket_id, "txn": other.transaction_id},
            )
        assert getattr(exc.value.orig, "sqlstate", None) == "23503"

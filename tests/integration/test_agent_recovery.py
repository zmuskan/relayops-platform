"""Approval, interruption and failure: the action happens once or not at all."""

import logging
from collections.abc import Callable
from typing import Any
from uuid import UUID

import anyio
import pytest
from mcp.client.stdio import StdioServerParameters
from pydantic import SecretStr
from sqlalchemy import create_engine, text

from relayops.agent import runs
from relayops.agent.graph import Nodes
from relayops.agent.prompts import EXTRACTION_SCHEMA
from relayops.agent.service import AgentService
from relayops.core.config import Settings
from relayops.core.llm import FakeLLM, LLMError, LLMOutputError
from relayops.data.scenarios import SCENARIOS
from relayops.db.tables import knowledge_documents
from relayops.evaluation.customers import EvalCustomer
from relayops.mcp_server.launch import server_parameters
from relayops.rag.retrieve import RetrievalError
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration

Patch = pytest.MonkeyPatch


def waiting(world: World) -> tuple[EvalCustomer, UUID]:
    """The flagship ticket, paused for approval."""
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    run_id = world.run(case.ticket_id, "transaction_charged_twice", uncertain=True)
    assert world.row(run_id).status == "awaiting_approval"
    return case, run_id


def break_once(patch: Patch, node: str, *, after: bool) -> None:
    """Make one step fail the first time: before it does anything, or after it did it all."""
    original = getattr(Nodes, node)
    broken: list[bool] = []

    async def faulty(self: Nodes, state: Any) -> Any:
        if not broken:
            broken.append(True)
            if after:
                await original(self, state)
            raise RuntimeError("injected")
        return await original(self, state)

    patch.setattr(Nodes, node, faulty)


def credits(world: World, case: EvalCustomer) -> int:
    return len(world.bank.credits_for(case.transaction_ids[0]))


# --- approval ---------------------------------------------------------------------------


def test_nothing_happens_before_a_decision(world: World) -> None:
    case, run_id = waiting(world)

    assert world.resume(run_id) is False
    assert world.row(run_id).status == "awaiting_approval"
    assert credits(world, case) == 0


def test_an_expired_proposal_goes_to_people(world: World) -> None:
    case, run_id = waiting(world)
    world.bank.make_overdue(world.row(run_id).awaiting_proposal_id)

    world.service.expire_overdue()
    anyio.run(world.service.resume_ready)

    assert world.row(run_id).status == "escalated"
    assert world.reasons(run_id)[-1] == "expired_proposal"
    assert credits(world, case) == 0


def test_approval_that_expires_before_execution_changes_nothing(
    world: World,
) -> None:
    case, run_id = waiting(world)
    world.decide(run_id, "approve")
    world.bank.make_overdue(world.row(run_id).awaiting_proposal_id)

    world.resume(run_id)

    assert world.row(run_id).status == "escalated"
    assert world.reasons(run_id)[-1] == "expired_proposal"
    assert credits(world, case) == 0


def test_two_resumes_at_once_execute_once(world: World) -> None:
    case, run_id = waiting(world)
    world.decide(run_id, "approve")
    results: list[bool] = []

    async def both() -> None:
        async def one() -> None:
            results.append(await world.service.resume(run_id))

        async with anyio.create_task_group() as group:
            group.start_soon(one)
            group.start_soon(one)

    anyio.run(both)

    assert sorted(results) == [False, True]
    assert credits(world, case) == 1
    assert world.resume(run_id) is False  # and a finished run cannot be resumed
    assert credits(world, case) == 1


def test_a_decision_that_beats_the_pause_is_not_lost(world: World, monkeypatch: Patch) -> None:
    original: Callable[..., None] = runs.pause

    def decided_first(app: Any, run_id: UUID) -> None:
        world.decide(run_id, "approve")
        original(app, run_id)

    monkeypatch.setattr(runs, "pause", decided_first)
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])

    run_id = world.run(case.ticket_id, "failed_transfer")

    assert world.row(run_id).status == "completed"
    assert credits(world, case) == 1


def test_two_tickets_about_one_transfer_share_a_proposal(world: World) -> None:
    case, first = waiting(world)
    body = "My UPI transfer of ₹8,500 failed but the money was debited."
    other_ticket = world.bank.ticket(case.customer_id, body)
    second = world.run(other_ticket, "failed_transfer")
    proposal_id = world.row(first).awaiting_proposal_id
    assert world.row(second).awaiting_proposal_id == proposal_id

    world.decide(first, "approve")
    anyio.run(world.service.resume_proposal, proposal_id)

    assert [world.row(r).status for r in (first, second)] == ["completed", "completed"]
    assert credits(world, case) == 1


# --- interruption -----------------------------------------------------------------------

BEFORE_PROPOSAL = ("understand", "classify", "retrieve", "investigate", "validate", "escalate")
AFTER_APPROVAL = ("execute", "respond", "save")


@pytest.mark.parametrize("node", BEFORE_PROPOSAL)
def test_a_break_before_the_proposal_fails_the_run(
    world: World, monkeypatch: Patch, node: str
) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    break_once(monkeypatch, node, after=True)

    run_id = world.run(case.ticket_id, "transaction_charged_twice", uncertain=True)

    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("failed", "internal_error")
    assert row.finished_at is not None
    assert world.ticket(case.ticket_id).status == "open"
    assert world.replies(case.ticket_id) == []
    # A new run may start, and works.
    assert world.row(world.run(case.ticket_id)).status == "awaiting_approval"


@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("node", AFTER_APPROVAL)
def test_a_break_after_approval_can_be_resumed_and_executes_once(
    world: World, monkeypatch: Patch, node: str, after: bool
) -> None:
    case, run_id = waiting(world)
    world.decide(run_id, "approve")
    break_once(monkeypatch, node, after=after)

    world.resume(run_id)
    if node != "save" or not after:
        row = world.row(run_id)
        assert (row.status, row.failure_reason) == ("awaiting_approval", "internal_error")
        anyio.run(world.service.resume_ready)  # never retries an error by itself
        assert world.row(run_id).status == "awaiting_approval"
        assert world.resume(run_id)

    assert world.row(run_id).status == "completed"
    assert credits(world, case) == 1
    assert len(world.proposals(run_id)) == 1
    assert len(world.replies(case.ticket_id)) == 2  # the interim one and the outcome


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_a_break_right_after_the_proposal_waits_for_approval(
    world: World, monkeypatch: Patch, decision: str
) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    break_once(monkeypatch, "propose", after=True)
    run_id = world.run(case.ticket_id, "failed_transfer")
    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("awaiting_approval", "internal_error")

    world.decide(run_id, decision)
    world.resume(run_id)

    approved = decision == "approve"
    assert world.row(run_id).status == ("completed" if approved else "escalated")
    assert credits(world, case) == (1 if approved else 0)
    assert len(world.proposals(run_id)) == 1
    assert len(world.replies(case.ticket_id)) == 2


@pytest.mark.parametrize("node", ["propose", "execute", "respond"])
def test_a_process_restart_loses_nothing(world: World, monkeypatch: Patch, node: str) -> None:
    async def died(*_: Any) -> None:
        """A dead process records nothing."""

    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    if node == "propose":
        break_once(monkeypatch, node, after=True)
        with monkeypatch.context() as dead:
            dead.setattr(AgentService, "_stop", died)
            run_id = world.run(case.ticket_id, "failed_transfer")
    else:
        run_id = world.run(case.ticket_id, "failed_transfer")
        world.decide(run_id, "approve")
        break_once(monkeypatch, node, after=True)
        with monkeypatch.context() as dead:
            dead.setattr(AgentService, "_stop", died)
            world.resume(run_id)
    assert world.row(run_id).status == "running"

    world.service.stop_orphans()
    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("awaiting_approval", "process_restart")
    if node == "propose":
        world.decide(run_id, "approve")
    anyio.run(world.service.resume_ready)

    assert world.row(run_id).status == "completed"
    assert credits(world, case) == 1


# --- failing dependencies ---------------------------------------------------------------


def test_a_model_outage_fails_the_run(world: World) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])

    run_id = world.run(case.ticket_id, "failed_transfer", llm=FakeLLM([LLMError("timeout")]))

    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("failed", "model_unavailable")
    assert world.calls(run_id) == []


def test_unusable_extraction_asks_the_customer(world: World) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    llm = FakeLLM([LLMOutputError("not json"), {"amount_rupees": []}, LLMOutputError("not json")])

    run_id = world.run(case.ticket_id, "failed_transfer", llm=llm)

    assert world.row(run_id).status == "completed"
    assert world.ticket(case.ticket_id).status == "awaiting_customer"
    assert world.calls(run_id) == []


def test_a_model_outage_while_explaining_still_answers(world: World) -> None:
    case = world.bank.scenario(SCENARIOS["unverified_account"])
    nothing = dict.fromkeys(EXTRACTION_SCHEMA["properties"])

    run_id = world.run(
        case.ticket_id, "verify_my_identity", llm=FakeLLM([nothing, [], LLMError("timeout")])
    )

    row = world.row(run_id)
    assert (row.status, row.final_state["response_source"]) == ("completed", "template")
    assert len(world.replies(case.ticket_id)) == 1


def test_an_mcp_server_that_does_not_start_fails_the_run(world: World) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    world.use(server=StdioServerParameters(command="python", args=["-c", "raise SystemExit(1)"]))

    run_id = world.run(case.ticket_id, "failed_transfer")

    assert world.row(run_id).failure_reason == "tool_server_failed"
    assert world.row(run_id).status == "failed"


def test_an_mcp_failure_at_resume_keeps_the_approval(world: World) -> None:
    case, run_id = waiting(world)
    world.decide(run_id, "approve")
    working = world.service.server
    world.use(server=StdioServerParameters(command="python", args=["-c", "raise SystemExit(1)"]))
    world.resume(run_id)
    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("awaiting_approval", "tool_server_failed")

    world.use(server=working)
    world.resume(run_id)

    assert world.row(run_id).status == "completed"
    assert credits(world, case) == 1


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("classify", "classifier_unavailable"),
        ("retrieve", "retrieval_unavailable"),
    ],
)
def test_missing_models_fail_the_run(world: World, change: str, code: str) -> None:
    def no_search(_: str) -> Any:
        raise RetrievalError("model files are missing")

    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    world.use(**{change: None if change == "classify" else no_search})

    run_id = world.run(case.ticket_id)

    assert world.row(run_id).failure_reason == code


def test_a_lost_database_is_recorded_and_hides_its_details(
    world: World, monkeypatch: Patch, caplog: pytest.LogCaptureFixture
) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    gone = create_engine("postgresql+psycopg://someone:hunter2@127.0.0.1:1/none")

    def unreachable(*_: Any) -> Any:
        with gone.connect():
            raise AssertionError("connected")

    monkeypatch.setattr("relayops.agent.facts.gather_facts", unreachable)
    with caplog.at_level(logging.INFO):
        run_id = world.run(case.ticket_id, "failed_transfer")

    assert world.row(run_id).failure_reason == "database_unavailable"
    assert "hunter2" not in caplog.text


def test_outdated_policies_stop_a_run(world: World) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    with world.bank.owner.begin() as conn:
        changed = conn.execute(
            knowledge_documents.update()
            .where(
                knowledge_documents.c.source_id == "POL-REFUND",
                knowledge_documents.c.superseded_by_version.is_(None),
            )
            .values(superseded_by_version=99)
            .returning(knowledge_documents.c.id)
        ).scalars()
        ids = list(changed)
    assert ids
    try:
        run_id = world.run(case.ticket_id, "failed_transfer")
        assert world.row(run_id).failure_reason == "policy_outdated"
        assert world.proposals(run_id) == []
    finally:
        with world.bank.owner.begin() as conn:
            conn.execute(
                knowledge_documents.update()
                .where(knowledge_documents.c.id.in_(ids))
                .values(superseded_by_version=None)
            )


def test_a_run_without_a_checkpoint_says_so(world: World) -> None:
    _, run_id = waiting(world)
    world.decide(run_id, "approve")
    with world.bank.owner.begin() as conn:
        conn.execute(text("DELETE FROM checkpoints WHERE thread_id = :id"), {"id": str(run_id)})

    world.resume(run_id)

    row = world.row(run_id)
    assert (row.status, row.failure_reason) == ("awaiting_approval", "checkpoint_missing")


def test_a_lost_database_while_looking_for_runs_does_not_stop_the_api(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    _, run_id = waiting(world)
    world.use(app=create_engine("postgresql+psycopg://someone:hunter2@127.0.0.1:1/none"))

    anyio.run(world.service.resume_ready)

    assert world.resume(run_id) is False
    assert "cannot look for runs" in caplog.text
    assert "hunter2" not in caplog.text


def test_flagship_with_the_real_server_process(
    world: World, settings: Settings, test_owner_url: str
) -> None:
    on_test = settings.model_copy(update={"owner_database_url": SecretStr(test_owner_url)})
    world.use(server=server_parameters(on_test, "unused"))
    case, run_id = waiting(world)
    world.decide(run_id, "approve")

    assert world.resume(run_id)

    assert world.row(run_id).status == "completed"
    assert credits(world, case) == 1

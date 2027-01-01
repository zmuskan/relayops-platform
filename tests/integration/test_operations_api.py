"""Run history and totals equal what the recorded rows say."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select

from relayops.agent import runs
from relayops.agent.metering import Prices
from relayops.core.llm import Usage
from relayops.data.scenarios import SCENARIOS
from relayops.db.tables import agent_runs, audit_events, tool_invocations
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration


@pytest.fixture
def client(world: World) -> TestClient:
    return world.api()


@pytest.fixture
def since(world: World) -> str:
    """Just before this test, by the database's clock. Other tests' runs stay out."""
    with world.bank.owner.connect() as conn:
        now: datetime = conn.execute(select(func.clock_timestamp())).scalar_one()
    return now.isoformat()


def totals(client: TestClient, since: str) -> Any:
    response = client.get("/operations/summary", params={"since": since})
    assert response.status_code == 200, response.text
    return response.json()


def test_an_empty_window_has_zeros_and_no_percentiles(client: TestClient) -> None:
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    body = totals(client, future)

    assert body["total_runs"] == 0
    assert body["step_time"] == {"samples": 0, "p50_ms": None, "p95_ms": None}
    assert body["decision_wait"] == {"samples": 0, "p50_ms": None, "p95_ms": None}
    for name in ("tools", "steps", "models", "runs_by_day"):
        assert body[name] == []
    assert body["runs_by_status"] == body["proposals_by_status"] == {}
    assert client.get("/runs", params={"since": future}).json() == {"runs": [], "total": 0}


def test_totals_match_the_rows_of_one_run(world: World, client: TestClient, since: str) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    run_id = world.run(case.ticket_id, "failed_transfer")
    world.decide(run_id, "approve")
    world.resume(run_id)

    body = totals(client, since)
    calls = world.calls(run_id)
    steps = [e for e in world.bank.events(run_id) if e.event_type.startswith("node.")]
    step_ms = sum(e.payload["duration_ms"] for e in steps)

    assert body["runs_by_status"] == {"completed": 1}
    assert body["proposals_by_status"] == {"executed": 1}
    assert body["escalations_by_reason"] == {"repeat_contact": 1}
    assert sum(t["calls"] for t in body["tools"]) == len(calls)
    assert sum(s["finished"] for s in body["steps"]) == len(steps)
    assert body["step_time"] == {"samples": 1, "p50_ms": step_ms, "p95_ms": step_ms}
    assert body["decision_wait"]["samples"] == 1
    assert [d["runs"] for d in body["runs_by_day"]] == [1]
    [line] = client.get("/runs", params={"since": since}).json()["runs"]
    assert (line["run_id"], line["step_ms"], line["tool_calls"]) == (
        str(run_id),
        step_ms,
        len(calls),
    )
    assert (line["proposal_status"], line["escalation_reasons"]) == ("executed", ["repeat_contact"])
    assert line["offline_stand_in"] is True


def test_refused_and_failed_calls_are_counted_apart(
    world: World, client: TestClient, since: str
) -> None:
    case = world.bank.case()
    base = {
        "run_id": case.run_id,
        "stage": "investigate",
        "tool": "test_tool",
        "input": {},
        "started_at": func.now(),
    }
    with world.bank.owner.begin() as conn:
        for allowed, error, duration in (
            (True, None, 10),
            (True, "timeout", 30),
            (False, "not_allowed", 999),
        ):
            conn.execute(
                insert(tool_invocations).values(
                    **base, allowed=allowed, error=error, duration_ms=duration
                )
            )

    [tool] = [t for t in totals(client, since)["tools"] if t["tool"] == "test_tool"]

    assert (tool["calls"], tool["refused"], tool["failed"]) == (3, 1, 1)
    assert (tool["duration"]["samples"], tool["duration"]["p50_ms"]) == (2, 20)


def test_cost_is_split_by_model_and_says_what_has_no_price(
    world: World, client: TestClient, since: str
) -> None:
    priced, unpriced = world.bank.case(), world.bank.case()
    for case in (priced, unpriced):
        world.bank.set(agent_runs, case.run_id, model_id="some-model")
    usage = Usage(input_tokens=1000, output_tokens=100)
    cost = Prices(1.0, 2.0).cost_usd_micros(usage)
    runs.add_usage(world.app, priced.run_id, usage, cost)
    runs.add_usage(world.app, unpriced.run_id, usage, None)

    [model] = [m for m in totals(client, since)["models"] if m["model_id"] == "some-model"]
    lines = client.get("/runs", params={"since": since}).json()["runs"]

    assert (model["runs"], model["unpriced_runs"], model["input_tokens"]) == (2, 1, 2000)
    assert model["cost_usd_micros"] == cost
    known = {line["run_id"]: line["cost_known"] for line in lines}
    assert known == {str(priced.run_id): True, str(unpriced.run_id): False}


def test_events_of_runs_that_no_longer_exist_are_not_counted(
    world: World, client: TestClient, since: str
) -> None:
    with world.bank.owner.begin() as conn:
        conn.execute(
            insert(audit_events).values(
                run_id=func.gen_random_uuid(),
                actor="agent",
                event_type="node.ghost",
                payload={"duration_ms": 5},
            )
        )

    assert "ghost" not in [s["step"] for s in client.get("/operations/summary").json()["steps"]]


def test_failures_are_listed_and_filtered(world: World, client: TestClient, since: str) -> None:
    case = world.bank.scenario(SCENARIOS["pending_transfer"])
    world.use(classify=None)
    run_id = world.run(case.ticket_id)

    body = totals(client, since)
    failed = client.get("/runs", params={"status": "failed", "since": since}).json()

    assert body["runs_by_failure"] == {"classifier_unavailable": 1}
    assert [s for s in body["steps"] if s["step"] == "classify"][0]["failed"] == 1
    assert [r["run_id"] for r in failed["runs"]] == [str(run_id)]
    assert client.get("/runs", params={"status": "completed", "since": since}).json()["total"] == 0


@pytest.mark.parametrize("query", ["status=x", "since=yesterday", "since=2026-01-01T00:00:00"])
def test_bad_run_filters(client: TestClient, query: str) -> None:
    assert client.get(f"/runs?{query}").status_code == 422

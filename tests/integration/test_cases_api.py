"""The ticket, run and proposal endpoints over the real database and agent."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from relayops.api.app import create_app
from relayops.api.cases import case_routes
from relayops.data.scenarios import SCENARIOS
from tests.integration.agent_world import World, says

pytestmark = pytest.mark.integration


@pytest.fixture
def client(world: World) -> TestClient:
    return TestClient(
        create_app(lambda: None, None, case_routes(world.app, world.approver, world.service))
    )


@pytest.fixture
def reader(world: World) -> TestClient:
    """The API without a language model."""
    return TestClient(create_app(lambda: None, None, case_routes(world.app, world.approver, None)))


def test_flagship_ticket_over_http(world: World, client: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])

    started = client.post(f"/tickets/{case.ticket_id}/runs")
    assert started.status_code == 202
    run_id = started.json()["run_id"]
    run = client.get(f"/runs/{run_id}").json()
    assert (run["status"], run["response"]) == ("awaiting_approval", None)
    assert client.post(f"/tickets/{case.ticket_id}/runs").status_code == 409
    assert client.post(f"/runs/{run_id}/resume").status_code == 409

    pending = client.get("/proposals", params={"limit": 200}).json()["proposals"]
    [proposal] = [p for p in pending if p["run_id"] == run_id]
    assert (proposal["amount_paise"], proposal["ticket_id"]) == (850_000, case.ticket_id)
    decision = {"staff_id": world.bank.staff_id(), "decision": "approve", "note": "checked"}
    decided = client.post(f"/proposals/{proposal['id']}/decision", json=decision)
    assert (decided.status_code, decided.json()["run_resume"]) == (200, "scheduled")
    again = client.post(f"/proposals/{proposal['id']}/decision", json=decision)
    assert again.status_code == 409

    done = client.get(f"/runs/{run_id}").json()
    assert (done["status"], done["proposal_id"]) == ("completed", proposal["id"])
    assert "The amount has been returned" in done["response"]
    assert done["citations"][0]["source_id"].startswith("POL-")
    kinds = [item["kind"] for item in done["timeline"]]
    assert set(kinds) == {"node", "tool", "chunk", "approval"}
    assert kinds.count("approval") == 1
    times = [item["at"] for item in done["timeline"]]
    assert times == sorted(times)
    ticket = client.get(f"/tickets/{case.ticket_id}").json()
    assert [r["run_id"] for r in ticket["runs"]] == [run_id]
    assert ticket["messages"][-1]["body"] == done["response"]
    assert client.post(f"/runs/{run_id}/resume").status_code == 409


def test_a_high_value_reversal_needs_a_supervisor(world: World, client: TestClient) -> None:
    world.use(classify=says("failed_transfer"))
    case = world.bank.scenario(SCENARIOS["failed_needs_reversal_high_value"])
    run_id = world.run(case.ticket_id, "failed_transfer")
    url = f"/proposals/{world.row(run_id).awaiting_proposal_id}/decision"

    refused = client.post(
        url, json={"staff_id": world.bank.staff_id("agent"), "decision": "approve"}
    )

    assert (refused.status_code, refused.json()) == (403, {"detail": "needs_supervisor"})
    assert world.row(run_id).status == "awaiting_approval"


def test_listing_proposals_expires_old_ones_and_moves_their_runs_on(
    world: World, client: TestClient
) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    run_id = world.run(case.ticket_id, "failed_transfer")
    proposal_id = world.row(run_id).awaiting_proposal_id
    world.bank.make_overdue(proposal_id)

    pending = client.get("/proposals", params={"limit": 200}).json()["proposals"]

    assert proposal_id not in [p["id"] for p in pending]
    assert world.row(run_id).status == "escalated"


def test_deciding_an_overdue_proposal_is_refused_and_still_moves_the_run_on(
    world: World, client: TestClient
) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    run_id = world.run(case.ticket_id, "failed_transfer")
    proposal_id = world.row(run_id).awaiting_proposal_id
    world.bank.make_overdue(proposal_id)

    response = client.post(
        f"/proposals/{proposal_id}/decision",
        json={"staff_id": world.bank.staff_id(), "decision": "approve"},
    )

    assert (response.status_code, response.json()) == (409, {"detail": "proposal_expired"})
    assert world.row(run_id).status == "escalated"
    assert world.bank.credits_for(case.transaction_ids[0]) == []


@pytest.mark.parametrize(
    ("method", "path", "body", "status"),
    [
        ("GET", "/tickets/999999999", None, 404),
        ("GET", "/tickets/0", None, 422),
        ("GET", "/tickets/99999999999999999999", None, 422),
        ("GET", "/tickets?status=nonsense", None, 422),
        ("GET", "/tickets?limit=0", None, 422),
        ("GET", "/tickets?limit=201", None, 422),
        ("GET", f"/runs/{uuid4()}", None, 404),
        ("GET", "/runs/not-a-uuid", None, 422),
        ("POST", "/tickets/999999999/runs", None, 404),
        ("POST", f"/runs/{uuid4()}/resume", None, 404),
        ("POST", "/proposals/999999999/decision", {"staff_id": 1, "decision": "approve"}, 404),
        ("POST", "/proposals/1/decision", {"staff_id": 1, "decision": "execute"}, 422),
        ("POST", "/proposals/1/decision", {"decision": "approve"}, 422),
        (
            "POST",
            "/proposals/1/decision",
            {"staff_id": 1, "decision": "approve", "note": "a\x00b"},
            422,
        ),
    ],
)
def test_bad_requests(
    client: TestClient, method: str, path: str, body: dict[str, object] | None, status: int
) -> None:
    assert client.request(method, path, json=body).status_code == status


def test_tickets_can_be_filtered_and_paged(world: World, reader: TestClient) -> None:
    first = reader.get("/tickets", params={"status": "open", "limit": 2}).json()["tickets"]
    second = reader.get("/tickets", params={"status": "open", "limit": 2, "offset": 2}).json()

    assert {t["status"] for t in first} == {"open"}
    assert not {t["id"] for t in first} & {t["id"] for t in second["tickets"]}


def test_without_a_model_reads_work_and_actions_do_not(world: World, reader: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])

    assert reader.get(f"/tickets/{case.ticket_id}").status_code == 200
    assert reader.get("/proposals").status_code == 200
    assert reader.post(f"/tickets/{case.ticket_id}/runs").status_code == 503
    assert world.ticket(case.ticket_id).status == "open"
    decision = {"staff_id": 1, "decision": "approve"}
    assert reader.post("/proposals/1/decision", json=decision).status_code == 503

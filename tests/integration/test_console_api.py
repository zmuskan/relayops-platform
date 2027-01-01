"""The endpoints behind the console: queue, customer, assignment, proposals, policies."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, insert, select
from sqlalchemy.exc import DBAPIError

from relayops.agent.offline_model import OFFLINE_MODEL_ID
from relayops.data.fixtures import FIXTURE_NOW
from relayops.data.scenarios import SCENARIOS
from relayops.db.tables import accounts, audit_events, escalations, staff, tickets
from tests.integration.agent_world import World

pytestmark = pytest.mark.integration


@pytest.fixture
def client(world: World) -> TestClient:
    return world.api()


def summary(client: TestClient, ticket_id: int) -> Any:
    return client.get(f"/tickets/{ticket_id}").json()["ticket"]


def found(client: TestClient, **params: Any) -> list[int]:
    return [
        t["id"] for t in client.get("/tickets", params={"limit": 200, **params}).json()["tickets"]
    ]


# --- system and staff ---------------------------------------------------------------------


def test_system_says_which_clock_and_model_are_in_use(client: TestClient) -> None:
    body = client.get("/system").json()

    assert body["policy_clock_fixed"] is True
    assert datetime.fromisoformat(body["policy_now"]) == FIXTURE_NOW
    assert (body["agent_model_id"], body["offline_stand_in"]) == (OFFLINE_MODEL_ID, True)


def test_system_without_an_agent(world: World) -> None:
    body = world.api(with_agent=False).get("/system").json()

    assert (body["agent_model_id"], body["offline_stand_in"]) == (None, False)


def test_staff_lists_both_roles(client: TestClient) -> None:
    roles = [s["role"] for s in client.get("/staff").json()["staff"]]

    assert set(roles) == {"agent", "supervisor"}


# --- classification and priority -----------------------------------------------------------


def test_a_new_ticket_is_unclassified_and_not_yet_assessed(
    world: World, client: TestClient
) -> None:
    case = world.bank.scenario(SCENARIOS["pending_transfer"])

    ticket = summary(client, case.ticket_id)

    assert ticket["classification"] == "unclassified"
    assert (ticket["priority"], ticket["priority_reason"]) == ("unassessed", "not_assessed")
    assert (ticket["intent"], ticket["last_run_id"]) == (None, None)


def test_an_uncertain_guess_is_not_shown_as_an_intent(world: World, client: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    run_id = world.run(case.ticket_id, "transaction_charged_twice", uncertain=True)

    ticket = summary(client, case.ticket_id)

    assert (ticket["classification"], ticket["intent"], ticket["workflow"]) == (
        "uncertain",
        None,
        None,
    )
    assert ticket["intent_confidence"] == pytest.approx(0.3)
    assert (ticket["last_run_id"], ticket["last_run_status"]) == (str(run_id), "awaiting_approval")


def test_a_certain_intent_is_shown_with_its_workflow(world: World, client: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    world.run(case.ticket_id, "failed_transfer")

    ticket = summary(client, case.ticket_id)

    assert (ticket["classification"], ticket["intent"], ticket["workflow"]) == (
        "classified",
        "failed_transfer",
        "failed_transfer",
    )


@pytest.mark.parametrize(
    ("reasons", "status", "expected"),
    [
        (["repeat_contact", "suspected_fraud"], "escalated", ("high", "suspected_fraud")),
        (["high_amount"], "awaiting_approval", ("high", "high_amount")),
        (["repeat_contact"], "awaiting_approval", ("medium", "awaiting_approval")),
        (["repeat_contact"], "open", ("medium", "escalated")),
        ([], "escalated", ("medium", "escalated")),
        ([], "open", ("normal", "nothing_flagged")),
        (["suspected_fraud"], "resolved", (None, None)),
    ],
)
def test_priority_follows_from_recorded_facts(
    world: World,
    client: TestClient,
    reasons: list[str],
    status: str,
    expected: tuple[str | None, str | None],
) -> None:
    case = world.bank.case()
    world.bank.finish_run(case.run_id)
    for reason in reasons:
        with world.bank.owner.begin() as conn:
            conn.execute(
                insert(escalations).values(
                    ticket_id=case.ticket_id, run_id=case.run_id, reason=reason
                )
            )
    world.bank.set(tickets, case.ticket_id, status=status)

    ticket = summary(client, case.ticket_id)

    assert (ticket["priority"], ticket["priority_reason"]) == expected
    level = expected[0]
    if level is not None:
        assert case.ticket_id in found(client, priority=level)
        for other in {"high", "medium", "unassessed", "normal"} - {level}:
            assert case.ticket_id not in found(client, priority=other)


def test_a_failed_run_does_not_count_as_assessed(world: World, client: TestClient) -> None:
    case = world.bank.case()
    world.bank.finish_run(case.run_id, status="failed")

    assert summary(client, case.ticket_id)["priority"] == "unassessed"


def test_sorting_by_priority_puts_high_first_and_resolved_last(
    world: World, client: TestClient
) -> None:
    case = world.bank.case()
    with world.bank.owner.begin() as conn:
        conn.execute(
            insert(escalations).values(
                ticket_id=case.ticket_id, run_id=case.run_id, reason="suspected_fraud"
            )
        )

    page = client.get("/tickets", params={"sort": "priority", "limit": 200}).json()
    levels = [t["priority"] for t in page["tickets"]]

    order = ["high", "medium", "unassessed", "normal", None]
    assert page["tickets"][0]["id"] == case.ticket_id
    assert [order.index(x) for x in levels] == sorted(order.index(x) for x in levels)


# --- search, filters, paging ----------------------------------------------------------------


def test_search_covers_code_subject_and_customer(world: World, client: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["card_blocked"])
    world.bank.say(case.ticket_id, "My card is blocked, I typed the wrong PIN.")
    ticket = summary(client, case.ticket_id)

    for text in (ticket["ticket_code"], "card NOT working", ticket["customer_code"], "arjun pil"):
        assert case.ticket_id in found(client, q=text), text
    assert found(client, q="no such thing anywhere") == []


@pytest.mark.parametrize("text", ["%", "_", "100%", "a_b", "\\", "'; DROP TABLE tickets; --"])
def test_search_text_is_taken_literally(client: TestClient, text: str) -> None:
    assert found(client, q=text) == []


def test_total_counts_all_matches_not_only_the_page(client: TestClient) -> None:
    everything = client.get("/tickets", params={"status": "open", "limit": 200}).json()
    page = client.get("/tickets", params={"status": "open", "limit": 3}).json()

    assert len(page["tickets"]) == 3
    assert page["total"] == everything["total"] == len(everything["tickets"])


def test_filters_combine(world: World, client: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    world.run(case.ticket_id, "failed_transfer")

    match = {"workflow": "failed_transfer", "status": "awaiting_approval"}
    assert case.ticket_id in found(client, **match, classification="classified")
    assert case.ticket_id not in found(client, **match, classification="uncertain")
    assert case.ticket_id not in found(client, workflow="refund")


@pytest.mark.parametrize(
    "query",
    ["priority=urgent", "workflow=x", "classification=x", "sort=x", "assigned_to=0", "q=a%00b"]
    + [f"q={'a' * 101}"],
)
def test_bad_filters_are_refused(client: TestClient, query: str) -> None:
    assert client.get(f"/tickets?{query}").status_code == 422


# --- customer --------------------------------------------------------------------------------


def test_customer_context_is_the_tickets_customer_and_masked(
    world: World, client: TestClient
) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    response = client.get(f"/tickets/{case.ticket_id}/customer")
    body = response.json()

    assert body["full_name"] == "Asha Menon"
    assert {t["transaction_id"] for t in body["transactions"]} == set(case.transaction_ids)
    assert case.ticket_id not in [t["id"] for t in body["other_tickets"]]
    assert len(body["other_tickets"]) == 2
    with world.bank.owner.connect() as conn:
        numbers = conn.execute(
            select(accounts.c.account_number).where(accounts.c.customer_id == case.customer_id)
        ).scalars()
        assert all(number not in response.text for number in numbers)
    assert "@example.test" not in response.text


def test_customer_of_an_unknown_ticket(client: TestClient) -> None:
    response = client.get("/tickets/999999999/customer")

    assert (response.status_code, response.json()) == (404, {"detail": "ticket not found"})


# --- assignment -----------------------------------------------------------------------------


def assignments(world: World, ticket_id: int) -> list[Any]:
    with world.bank.owner.connect() as conn:
        rows = conn.execute(
            select(audit_events)
            .where(
                audit_events.c.event_type == "ticket.assigned",
                audit_events.c.payload["ticket_id"].as_integer() == ticket_id,
            )
            .order_by(audit_events.c.id)
        )
        return list(rows.all())


def test_assigning_and_releasing_a_ticket_is_audited(world: World, client: TestClient) -> None:
    case = world.bank.case()
    member, boss = world.bank.staff_id("agent"), world.bank.staff_id("supervisor")
    url = f"/tickets/{case.ticket_id}/assignment"

    given = client.put(url, json={"staff_id": member, "changed_by": boss})
    assert (given.status_code, given.json()["assigned_to"]["id"]) == (200, member)
    assert case.ticket_id in found(client, assigned_to=member)
    assert case.ticket_id not in found(client, unassigned=True)
    again = client.put(url, json={"staff_id": member, "changed_by": boss})
    assert again.status_code == 200
    released = client.put(url, json={"staff_id": None, "changed_by": member})
    assert released.json()["assigned_to"] is None
    assert case.ticket_id in found(client, unassigned=True)

    events = assignments(world, case.ticket_id)
    changes = [(e.payload["from_staff_id"], e.payload["to_staff_id"]) for e in events]
    assert changes == [(None, member), (member, None)]  # repeating it changed nothing
    assert events[0].actor == "console"
    assert events[0].payload["changed_by"] == boss
    assert events[0].payload["ticket_code"] == given.json()["ticket_code"]


@pytest.mark.parametrize(
    ("ticket", "body", "status"),
    [
        (999_999_999, {"staff_id": 1, "changed_by": 1}, 404),
        (None, {"staff_id": 999_999, "changed_by": 1}, 404),
        (None, {"staff_id": 1, "changed_by": 999_999}, 404),
        (None, {"staff_id": None, "changed_by": 999_999}, 404),
        (None, {"staff_id": 1}, 422),
        (None, {"changed_by": 1}, 422),
        (None, {"staff_id": 0, "changed_by": 1}, 422),
        (None, {"staff_id": True, "changed_by": 1}, 422),
        (None, {"staff_id": 1, "changed_by": "1"}, 422),
    ],
)
def test_bad_assignments_change_nothing(
    world: World, client: TestClient, ticket: int | None, body: dict[str, Any], status: int
) -> None:
    case = world.bank.case()
    response = client.put(f"/tickets/{ticket or case.ticket_id}/assignment", json=body)

    assert response.status_code == status
    assert world.ticket(case.ticket_id).assigned_staff_id is None
    assert assignments(world, case.ticket_id) == []


@pytest.mark.parametrize("role", ["relay_tools", "relay_approver"])
@pytest.mark.parametrize(
    "event",
    [
        {"actor": "console", "event_type": "note"},
        {"actor": "mcp_server", "event_type": "ticket.assigned"},
    ],
)
def test_only_the_api_can_write_assignment_events(
    role_engine: Callable[[str], Engine], role: str, event: dict[str, str]
) -> None:
    with role_engine(role).connect() as conn, pytest.raises(DBAPIError) as error:
        conn.execute(insert(audit_events).values(**event))
    assert getattr(error.value.orig, "sqlstate", None) == "42501"


# --- proposals ------------------------------------------------------------------------------


def test_proposal_detail_before_and_after_the_decision(world: World, client: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    run_id = world.run(case.ticket_id, "failed_transfer")
    proposal_id = world.row(run_id).awaiting_proposal_id
    url = f"/proposals/{proposal_id}"

    before = client.get(url).json()
    assert before["proposal"]["status"] == "pending_approval"
    assert before["proposal"]["needs_supervisor"] is False
    assert before["kyc_status"] == "verified"
    assert before["transaction"]["transaction_id"] == case.transaction_ids[0]
    assert before["transaction"]["masked_account_number"].startswith("****")
    assert (before["card"], before["decision"], before["execution_result"]) == (None, None, None)
    assert before["runs"] == [
        {
            "run_id": str(run_id),
            "ticket_id": case.ticket_id,
            "status": "awaiting_approval",
            "failure_reason": None,
        }
    ]

    member = world.bank.staff_id()
    client.post(f"{url}/decision", json={"staff_id": member, "decision": "approve", "note": "ok"})
    after = client.get(url).json()
    assert after["proposal"]["status"] == "executed"
    assert after["decision"]["staff_id"] == member
    assert after["transaction"]["status"] == "reversed"
    assert after["transaction"]["reversed_by_transaction_id"] is not None
    assert after["runs"][0]["status"] == "completed"
    decided = client.get("/proposals", params={"status": "decided", "limit": 200}).json()
    [listed] = [p for p in decided["proposals"] if p["id"] == proposal_id]
    assert listed["decided_by"] == world.bank.row(staff, member).full_name
    assert listed["decided_at"] == after["decision"]["decided_at"]
    assert "pending_approval" not in {p["status"] for p in decided["proposals"]}
    assert decided["total"] >= 1


def test_every_ticket_waiting_on_a_proposal_is_named(world: World, client: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["example_failed_with_debit"])
    second = world.bank.ticket(
        case.customer_id, "My transfer of 8,500 rupees on 12 November failed. Money was deducted."
    )
    first_run = world.run(case.ticket_id, "failed_transfer")
    second_run = world.run(second, "failed_transfer")
    proposal_id = world.row(first_run).awaiting_proposal_id
    assert world.row(second_run).awaiting_proposal_id == proposal_id

    runs = client.get(f"/proposals/{proposal_id}").json()["runs"]

    assert [r["ticket_id"] for r in runs] == [case.ticket_id, second]


def test_a_card_proposal_shows_the_card(world: World, client: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["card_blocked"])
    world.bank.say(case.ticket_id, "My card is blocked, I typed the wrong PIN.")
    run_id = world.run(case.ticket_id, "card_not_working")

    body = client.get(f"/proposals/{world.row(run_id).awaiting_proposal_id}").json()

    assert body["card"]["blocked_reason"] == "wrong_pin_attempts"
    assert (body["transaction"], body["proposal"]["amount_paise"]) == (None, None)
    assert body["proposal"]["needs_supervisor"] is False


@pytest.mark.parametrize(("amount", "needed"), [(4_999_999, False), (5_000_000, True)])
def test_the_supervisor_hint_matches_the_database_limit(
    world: World, client: TestClient, amount: int, needed: bool
) -> None:
    case = world.bank.case(amount_paise=amount)
    proposal_id = world.bank.propose(case)

    body = client.get(f"/proposals/{proposal_id}").json()
    assert body["proposal"]["needs_supervisor"] is needed
    refused = client.post(
        f"/proposals/{proposal_id}/decision",
        json={"staff_id": world.bank.staff_id("agent"), "decision": "approve"},
    )
    assert (refused.status_code == 403) is needed


def test_unknown_proposal(client: TestClient) -> None:
    assert client.get("/proposals/999999999").status_code == 404


# --- policies -------------------------------------------------------------------------------


def test_policy_text_by_section(client: TestClient) -> None:
    body = client.get("/policies/POL-DISPUTE/versions/2").json()

    assert body["superseded_by_version"] is None
    assert len({s["section"] for s in body["sections"]}) == len(body["sections"]) > 1
    assert all(s["text"] and not s["text"].startswith(body["title"]) for s in body["sections"])


def test_an_old_policy_version_says_it_was_superseded(client: TestClient) -> None:
    assert client.get("/policies/POL-DISPUTE/versions/1").json()["superseded_by_version"] == 2


@pytest.mark.parametrize(
    ("path", "status"),
    [("POL-NONE/versions/1", 404), ("POL-DISPUTE/versions/9", 404), ("pol'x/versions/1", 422)],
)
def test_unknown_policies(client: TestClient, path: str, status: int) -> None:
    assert client.get(f"/policies/{path}").status_code == status


def test_staff_ids_are_the_recorded_ones(world: World, client: TestClient) -> None:
    with world.bank.owner.connect() as conn:
        ids = list(conn.execute(select(staff.c.id).order_by(staff.c.id)).scalars())

    assert [s["id"] for s in client.get("/staff").json()["staff"]] == ids


def test_sla_dates_are_set_once_a_run_started(world: World, client: TestClient) -> None:
    case = world.bank.scenario(SCENARIOS["pending_transfer"])
    assert summary(client, case.ticket_id)["resolution_due_at"] is None
    world.run(case.ticket_id, "pending_transfer", now=FIXTURE_NOW + timedelta(hours=1))

    assert summary(client, case.ticket_id)["resolution_due_at"] is not None

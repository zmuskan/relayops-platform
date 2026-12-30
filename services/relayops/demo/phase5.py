"""Phase 5 demo: the ₹8,500 reversal, from investigation to an approved execution.

Run: python tasks.py demo-approval, after `rebuild-db --target dev`. It starts the real MCP
server as a child process and works on the DEV database. No model is involved: the calls the
agent will choose in Phase 6 are written out here. It leaves its run, proposal and reversal
behind, so a second run needs a fresh rebuild. Exit code 0 only if every step went as expected.
"""

import sys
from typing import Any
from uuid import UUID

import anyio
from mcp import Client
from sqlalchemy import Engine, func, insert, select, update

from relayops.agent.tool_gateway import ToolGateway, ToolOutcome
from relayops.core.config import Settings, load_ml_settings, load_settings, role_url
from relayops.db.approvals import record_decision
from relayops.db.engine import create_engine_for
from relayops.db.roles import passwords_from
from relayops.db.tables import agent_runs, staff, tickets, transactions
from relayops.mcp_server.launch import server_parameters

FLAGSHIP_TICKET = "TKT-9001-3"
OTHER_CUSTOMERS_TRANSACTION = 1


class DemoFailed(Exception):
    """A step did not do what the design says."""


def expect(label: str, outcome: ToolOutcome, **wanted: object) -> dict[str, Any]:
    """Print the step; fail unless every named field of the result has the wanted value."""
    result = outcome.result or {}
    seen = {key: result.get(key) for key in wanted} or {"error": outcome.error}
    print(f"  {label:<52} -> {', '.join(f'{k}={v}' for k, v in seen.items())}")
    if wanted and seen != wanted:
        raise DemoFailed(f"{label}: expected {wanted}, got {outcome}")
    return result


def expect_refused(label: str, outcome: ToolOutcome, error: str) -> None:
    expect(label, outcome)
    if outcome.allowed or outcome.error != error:
        raise DemoFailed(f"{label}: expected refusal {error}, got {outcome}")


def start_run(app: Engine) -> tuple[UUID, int]:
    """Create a run for the flagship ticket; return it with the id of the failed transfer."""
    with app.begin() as conn:
        ticket = conn.execute(
            select(tickets).where(tickets.c.ticket_code == FLAGSHIP_TICKET)
        ).one_or_none()
        if ticket is None:
            raise DemoFailed("no fixture data: run `python tasks.py rebuild-db --target dev --yes`")
        run_id = conn.execute(
            insert(agent_runs).values(ticket_id=ticket.id).returning(agent_runs.c.id)
        ).scalar_one()
        # The earlier contacts are linked to the transfer; this one is not yet.
        transaction_id = conn.execute(
            select(tickets.c.transaction_id)
            .where(
                tickets.c.customer_id == ticket.customer_id,
                tickets.c.transaction_id.is_not(None),
            )
            .distinct()
        ).scalar_one()
        status = conn.execute(
            select(transactions.c.status).where(transactions.c.id == transaction_id)
        ).scalar_one()
        if status != "failed":
            raise DemoFailed("this demo already ran: rebuild the dev database first")
    return run_id, transaction_id


async def walk_through(settings: Settings, app: Engine, approver: Engine) -> None:
    run_id, transaction_id = start_run(app)
    with approver.connect() as conn:
        staff_id = conn.execute(select(staff.c.id).where(staff.c.role == "agent").limit(1)).scalar()
    if staff_id is None:
        raise DemoFailed("no staff in the fixture data")
    finished = False
    try:
        async with Client(server_parameters(settings, str(load_ml_settings().hf_home))) as client:
            gateway = await ToolGateway.for_run(app, client, run_id)
            target = {"transaction_id": transaction_id}

            print("Investigate (read-only, scoped to the ticket's customer)")
            details = await gateway.call("investigate", "get_transfer_details", target)
            if (details.result or {}).get("transfer", {}).get("status") != "failed":
                raise DemoFailed(f"unexpected transfer: {details}")
            expect("the customer's failed transfer", details, found=True)
            foreign = {"transaction_id": OTHER_CUSTOMERS_TRANSACTION}
            outcome = await gateway.call("investigate", "get_transfer_details", foreign)
            expect("another customer's transaction", outcome, found=False)
            outcome = await gateway.call("investigate", "get_customer_profile", {"customer_id": 1})
            expect_refused("a customer id chosen by the caller", outcome, "scope_argument_supplied")
            outcome = await gateway.call(
                "investigate", "execute_approved_action", {"proposal_id": 1}
            )
            expect_refused("execute while investigating", outcome, "tool_not_allowed")

            print("Propose, then try to execute without approval")
            request = {"action_type": "reversal", **target}
            outcome = await gateway.call("propose", "propose_refund", request)
            proposal = expect("propose the reversal", outcome, status="pending_approval")
            execute = {"proposal_id": proposal["proposal_id"]}
            outcome = await gateway.call("execute", "execute_approved_action", execute)
            expect("execute before approval", outcome, reason="not_approved")

            print("A person approves, then execute twice")
            decision = record_decision(
                approver, proposal["proposal_id"], staff_id, "approve", "demo"
            )
            print(f"  {'staff decision':<52} -> {decision.status}")
            outcome = await gateway.call("execute", "execute_approved_action", execute)
            first = expect("execute", outcome, reason="ok")
            outcome = await gateway.call("execute", "execute_approved_action", execute)
            again = expect("execute again", outcome, reason="already_executed")
            if first["execution_result"] != again["execution_result"]:
                raise DemoFailed("the second execution returned a different result")
            outcome = await gateway.call("investigate", "get_transfer_details", target)
            if (outcome.result or {}).get("transfer", {}).get("status") != "reversed":
                raise DemoFailed(f"the transfer was not reversed: {outcome}")
            print(f"  {'the transfer now':<52} -> status=reversed")
        finished = True
    finally:
        with app.begin() as conn:
            conn.execute(
                update(agent_runs)
                .where(agent_runs.c.id == run_id)
                .values(status="completed" if finished else "failed", finished_at=func.now())
            )


def main() -> int:
    settings = load_settings()
    url, passwords = settings.owner_database_url.get_secret_value(), passwords_from(settings)
    app = create_engine_for(role_url(url, "relay_app", passwords["relay_app"]))
    approver = create_engine_for(role_url(url, "relay_approver", passwords["relay_approver"]))
    failed = False
    print("RelayOps Phase 5 demo - no state change without a human approval (dev database)")
    try:
        anyio.run(walk_through, settings, app, approver)
    except* DemoFailed as failures:  # grouped when raised while the MCP client is open
        failed = True
        first: BaseException = failures
        while isinstance(first, BaseExceptionGroup):
            first = first.exceptions[0]
        print(f"UNEXPECTED RESULT: {first}", file=sys.stderr)
    finally:
        app.dispose()
        approver.dispose()
    if failed:
        return 1
    print("All expectations held.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

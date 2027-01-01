"""Phase 6 demo: the flagship ticket over HTTP, with a restart while it waits for approval.

Run: python tasks.py demo-agent, after `rebuild-db --target dev` and `ingest-policies`. It
starts the real API on the DEV database, with the trained classifier, the policy search and
the MCP server. The language model is the offline stand-in, whatever `.env` says, so a run
costs nothing. It leaves its run and reversal behind: a second run needs a fresh rebuild.
`--report FILE` also saves what was printed. Exit code 0 only if every step went as expected.
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import select

from relayops.agent.reply import rupees
from relayops.core.config import load_settings, role_url
from relayops.db.engine import create_engine_for
from relayops.db.roles import passwords_from
from relayops.db.tables import staff

FLAGSHIP_TICKET = "TKT-9001-3"
OFFLINE = {
    "RELAYOPS_LLM_PROVIDER": "offline",
    "RELAYOPS_DEMO_NOW": "2026-11-20T10:00:00+05:30",
}
START_SECONDS = 120
RUN_SECONDS = 180
REQUEST_SECONDS = 30
POLL_SECONDS = 0.5


class DemoFailed(Exception):
    """A step did not do what the design says."""


class Demo:
    def __init__(self, base_url: str) -> None:
        self._base_url = base_url
        self.lines: list[str] = []

    def say(self, line: str = "") -> None:
        print(line, flush=True)
        self.lines.append(line)

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        request = urllib.request.Request(
            self._base_url + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_SECONDS) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def expect(self, status: int, method: str, path: str, body: Any = None) -> Any:
        got, answer = self.call(method, path, body)
        self.say(f"  {method} {path} -> {got}")
        if got != status:
            raise DemoFailed(f"{method} {path}: expected {status}, got {got} {answer}")
        return answer

    def until(self, run_id: str, wanted: str) -> Any:
        deadline = time.monotonic() + RUN_SECONDS
        while time.monotonic() < deadline:
            _, run = self.call("GET", f"/runs/{run_id}")
            if run["status"] == wanted and run["failure_reason"] is None:
                self.say(f"  the run is now: {wanted}")
                return run
            if run["status"] != "running" and run["failure_reason"]:
                raise DemoFailed(f"the run stopped: {run['failure_reason']}")
            time.sleep(POLL_SECONDS)
        raise DemoFailed(f"the run did not reach {wanted}")


@contextmanager
def api_server(demo: Demo, port: int) -> Iterator[None]:
    """The API as its own process, as `tasks.py api` starts it."""
    command = [sys.executable, "-m", "uvicorn", "--factory", "relayops.api.main:build_app"]
    process = subprocess.Popen(
        [*command, "--port", str(port), "--log-level", "warning"], env={**os.environ, **OFFLINE}
    )
    try:
        deadline = time.monotonic() + START_SECONDS
        while True:
            if process.poll() is not None:
                raise DemoFailed("the API did not start; its error is above")
            try:
                _, health = demo.call("GET", "/health")
                break
            except (urllib.error.URLError, ConnectionError):
                if time.monotonic() > deadline:
                    raise DemoFailed("the API did not answer in time") from None
                time.sleep(POLL_SECONDS)
        if health["model"] != "ok":
            raise DemoFailed("no trained classifier: run `python tasks.py train-intent` first")
        yield
    finally:
        process.terminate()
        process.wait(timeout=30)


def show_timeline(demo: Demo, run: Any) -> None:
    for item in run["timeline"]:
        detail = item["detail"]
        if item["kind"] == "tool":
            verdict = "ok" if detail["error"] is None else detail["error"]
            took = f"{detail['duration_ms']} ms"
            demo.say(f"    tool  {detail['stage']}: {detail['tool']} -> {verdict}, {took}")
        elif item["kind"] == "node":
            facts = {k: v for k, v in detail.items() if k not in ("event", "policy_basis")}
            demo.say(f"    step  {detail['event']}: {json.dumps(facts, ensure_ascii=False)}")
        elif item["kind"] == "approval":
            demo.say(f"    staff decision: {detail['decision']}")


def find_ticket(demo: Demo) -> Any:
    offset = 0
    while page := demo.call("GET", f"/tickets?limit=200&offset={offset}")[1]["tickets"]:
        for ticket in page:
            if ticket["ticket_code"] == FLAGSHIP_TICKET:
                return ticket
        offset += len(page)
    raise DemoFailed("no fixture data: run `python tasks.py rebuild-db --target dev --yes`")


def staff_member() -> int:
    """The demo staff picker: there is no login in this project."""
    settings = load_settings()
    password = passwords_from(settings)["relay_approver"]
    url = role_url(settings.owner_database_url.get_secret_value(), "relay_approver", password)
    engine = create_engine_for(url)
    try:
        with engine.connect() as conn:
            query = select(staff.c.id).where(staff.c.role == "agent").order_by(staff.c.id).limit(1)
            return int(conn.execute(query).scalar_one())
    finally:
        engine.dispose()


def walk_through(demo: Demo, port: int) -> None:
    with api_server(demo, port):
        ticket = find_ticket(demo)
        if ticket["status"] != "open":
            raise DemoFailed("this demo already ran: rebuild the dev database first")
        detail = demo.call("GET", f"/tickets/{ticket['id']}")[1]
        demo.say(f"Ticket {FLAGSHIP_TICKET}: {detail['messages'][-1]['body']}")
        demo.say("\n1. The agent investigates and proposes")
        run_id = demo.expect(202, "POST", f"/tickets/{ticket['id']}/runs")["run_id"]
        run = demo.until(run_id, "awaiting_approval")
        show_timeline(demo, run)
        demo.expect(409, "POST", f"/runs/{run_id}/resume")
        demo.say("  nothing runs without a decision")

    demo.say("\n2. The API is stopped and started again; the run still waits")
    with api_server(demo, port):
        demo.until(run_id, "awaiting_approval")
        proposals = demo.expect(200, "GET", "/proposals")["proposals"]
        proposal = next(p for p in proposals if p["run_id"] == run_id)
        demo.say(f"  waiting: {proposal['action_type']} of {rupees(proposal['amount_paise'])}")

        demo.say("\n3. A person approves; the agent executes and replies")
        decision = {"staff_id": staff_member(), "decision": "approve", "note": "demo"}
        demo.expect(200, "POST", f"/proposals/{proposal['id']}/decision", decision)
        before = len(run["timeline"])
        run = demo.until(run_id, "completed")
        show_timeline(demo, {"timeline": run["timeline"][before:]})
        demo.expect(409, "POST", f"/proposals/{proposal['id']}/decision", decision)
        demo.expect(409, "POST", f"/runs/{run_id}/resume")
        executions = [
            i for i in run["timeline"] if i["detail"].get("tool") == "execute_approved_action"
        ]
        if len(executions) != 1:
            raise DemoFailed(f"expected one execution, found {len(executions)}")
        ticket = demo.call("GET", f"/tickets/{ticket['id']}")[1]["ticket"]
        demo.say(f"\nReply to the customer (ticket now: {ticket['status']}):\n")
        demo.say(run["response"])
        demo.say(f"\nModel: {run['model_id']}, cost {run['cost_usd_micros']} micro-USD")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    arguments = parser.parse_args()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    demo = Demo(f"http://127.0.0.1:{port}")
    demo.say("RelayOps Phase 6 demo - the flagship ticket, from message to approved reversal")
    try:
        walk_through(demo, port)
    except DemoFailed as failure:
        print(f"UNEXPECTED RESULT: {failure}", file=sys.stderr)
        return 1
    demo.say("\nAll expectations held.")
    if arguments.report is not None:
        arguments.report.parent.mkdir(parents=True, exist_ok=True)
        arguments.report.write_text("\n".join(demo.lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

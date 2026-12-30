"""Call the whole MCP surface through MCP Inspector's CLI and save what came back.

Needs Node, `rag-models`, the DEV database rebuilt with policies ingested, and one finished
`demo-approval` (its proposal is the target of the action tools).
Run: uv run python scripts/inspect_mcp.py. Writes reports/phase5/mcp_inspector.md.
"""

import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

from sqlalchemy import Engine, func, insert, select, update

from relayops.core.config import load_settings, role_url
from relayops.core.git import current_commit
from relayops.db.engine import create_engine_for
from relayops.db.tables import action_proposals, agent_runs, tickets, transactions

INSPECTOR = "@modelcontextprotocol/inspector@2.21.0"
REPORT = Path("reports/phase5/mcp_inspector.md")
MAX_SHOWN = 600


def tool(name: str, **arguments: object) -> list[str]:
    pairs = [part for key, value in arguments.items() for part in ("--tool-arg", f"{key}={value}")]
    return ["--method", "tools/call", "--tool-name", name, *pairs]


def app_engine() -> Engine:
    settings = load_settings()
    return create_engine_for(
        role_url(
            settings.owner_database_url.get_secret_value(),
            "relay_app",
            settings.relay_app_password.get_secret_value(),
        )
    )


def close_run(engine: Engine, run_id: UUID) -> None:
    """A ticket has one active run at most, so an open one would block the next script or demo."""
    with engine.begin() as conn:
        conn.execute(
            update(agent_runs)
            .where(agent_runs.c.id == run_id)
            .values(status="completed", finished_at=func.now())
        )


def requests(engine: Engine) -> tuple[UUID, list[list[str]]]:
    """An open run, and every tool, resource and prompt plus calls that must be refused."""
    with engine.connect() as conn:
        proposal = conn.execute(
            select(action_proposals, tickets.c.customer_id, transactions.c.account_id)
            .join(tickets, action_proposals.c.ticket_id == tickets.c.id)
            .join(transactions, action_proposals.c.transaction_id == transactions.c.id)
            .where(action_proposals.c.status == "executed")
            .limit(1)
        ).one_or_none()
        if proposal is None:
            raise SystemExit("run `python tasks.py demo-approval` first")
    with engine.begin() as conn:  # proposing and escalating need a run that is still open
        open_run = conn.execute(
            insert(agent_runs).values(ticket_id=proposal.ticket_id).returning(agent_runs.c.id)
        ).scalar_one()
    me = {"customer_id": proposal.customer_id}
    run = {"run_id": open_run}
    transaction = {"transaction_id": proposal.transaction_id}
    customer_uri = f"relayops://customers/{proposal.customer_id}"
    return open_run, [
        ["--method", "tools/list"],
        ["--method", "resources/templates/list"],
        ["--method", "prompts/list"],
        tool("get_customer_profile", **me),
        tool("get_account_summary", **me, account_id=proposal.account_id),
        tool("get_transaction_history", **me, account_id=proposal.account_id, limit=2),
        tool("get_transaction_status", **me, **transaction),
        tool("get_transfer_details", **me, **transaction),
        tool("get_transfer_details", customer_id=1, **transaction),
        tool("get_ticket_history", **me, ticket_id=proposal.ticket_id),
        tool("search_knowledge_base", query="When can a manual reversal be proposed?"),
        tool("search_knowledge_base", query="What is the best pizza topping?"),
        tool("propose_refund", **run, action_type="reversal", **transaction),
        tool("create_escalation", **run, reason="repeat_contact"),
        tool("execute_approved_action", run_id=proposal.run_id, proposal_id=proposal.id),
        tool("execute_approved_action", **run, proposal_id=999999),
        tool("run_sql", sql="SELECT 1"),
        ["--method", "resources/read", "--uri", f"{customer_uri}/case-summary"],
        ["--method", "resources/read", "--uri", f"{customer_uri}/accounts/{proposal.account_id}"],
        ["--method", "resources/read", "--uri", "relayops://policies/POL-DISPUTE/1"],
        ["--method", "prompts/get", "--prompt-name", "investigation_template"]
        + ["--prompt-args", f"ticket_id={proposal.ticket_id}"],
        ["--method", "prompts/get", "--prompt-name", "escalation_template"]
        + ["--prompt-args", "reason=high_amount", "evidence_summary=checked the transfer"],
    ]


def summarise(raw: str) -> str:
    """Lists as names; everything else as compact JSON, cut to a readable length."""
    try:
        answer = json.loads(raw)
    except ValueError:
        return raw.strip()[:MAX_SHOWN]
    for key in ("tools", "resourceTemplates", "prompts"):
        if key in answer:
            return ", ".join(item["name"] for item in answer[key])
    shown = answer.get("structuredContent", answer)
    text = json.dumps(shown, ensure_ascii=False)
    prefix = "isError: " if answer.get("isError") else ""
    return prefix + (text if len(text) <= MAX_SHOWN else text[:MAX_SHOWN] + " ...")


def inspect(npx: str, request: list[str]) -> tuple[int, str]:
    server = [sys.executable, "-m", "relayops.mcp_server.launch"]
    result = subprocess.run(
        [npx, "-y", INSPECTOR, "--cli", *server, *request],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return result.returncode, summarise(result.stdout or result.stderr)


def main() -> int:
    npx = shutil.which("npx")
    if npx is None:
        print("npx was not found: install Node.js", file=sys.stderr)
        return 1
    commit = current_commit(Path.cwd())
    engine = app_engine()
    run_id, planned = requests(engine)
    try:
        inspect(npx, planned[0])  # downloads Inspector once, before the parallel calls
        with ThreadPoolExecutor(4) as pool:
            answers = list(pool.map(lambda request: inspect(npx, request), planned))
    finally:
        close_run(engine, run_id)
        engine.dispose()
    lines = [
        "# MCP Inspector run",
        "",
        f"Written by `scripts/inspect_mcp.py` at commit `{commit}`, with `{INSPECTOR}` in CLI "
        "mode against the server started by `python tasks.py mcp-server`, on a fixture "
        "database after `demo-approval`. Long answers are cut.",
    ]
    for request, (code, answer) in zip(planned, answers, strict=True):
        lines += [
            "",
            f"## `{' '.join(request)}`",
            "",
            f"Exit code {code}",
            "",
            "```",
            answer,
            "```",
        ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(planned)} requests, report in {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

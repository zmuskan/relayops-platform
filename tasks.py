"""Run project commands through uv and npm without relying on shell parsing."""

import argparse
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Training smoke tests and model-dependent tests are opt-in (see pyproject markers).
DEFAULT_TEST_MARKERS = "not slow and not model"

WEB = ["npm", "--prefix", "apps/web"]
WEB_CHECKS = ("format:check", "lint", "typecheck", "types:check", "test", "build")
WHERE_TO_GET = {
    "uv": "https://docs.astral.sh/uv/",
    "npm": "https://nodejs.org/ (version in apps/web/.nvmrc)",
}

PASSWORD_KEYS = (
    "RELAYOPS_RELAY_APP_PASSWORD",
    "RELAYOPS_RELAY_READONLY_PASSWORD",
    "RELAYOPS_RELAY_TOOLS_PASSWORD",
    "RELAYOPS_RELAY_APPROVER_PASSWORD",
)


def build_parser() -> argparse.ArgumentParser:
    """Keep command arguments explicit so invocations work across shells."""
    parser = argparse.ArgumentParser(prog="tasks.py")
    commands = parser.add_subparsers(dest="command", required=True)

    for name in (
        "setup",
        "format",
        "lint",
        "typecheck",
        "check",
        "db-check",
        "demo",
        "api",
        "data-download",
        "gpu-check",
        "rag-models",
        "mcp-server",
        "demo-approval",
        "web-dev",
        "web-check",
        "web-e2e",
        "web-types",
    ):
        commands.add_parser(name)

    web_setup_parser = commands.add_parser("web-setup")
    web_setup_parser.add_argument("--browser", action="store_true")

    agent_parser = commands.add_parser("demo-agent")
    agent_parser.add_argument("--report")

    test_parser = commands.add_parser("test")
    test_flags = test_parser.add_mutually_exclusive_group()
    test_flags.add_argument("--unit", action="store_true")
    test_flags.add_argument("--integration", action="store_true")
    test_flags.add_argument("--model", action="store_true")

    train_parser = commands.add_parser("train-intent")
    train_parser.add_argument("--quick", action="store_true")
    train_parser.add_argument("--allow-cpu", action="store_true")
    train_parser.add_argument("--report-dir")

    for name in ("db-roles", "migrate"):
        target_parser = commands.add_parser(name)
        target_parser.add_argument("--target", required=True, choices=("dev", "test"))

    rebuild_parser = commands.add_parser("rebuild-db")
    rebuild_parser.add_argument("--target", required=True, choices=("dev", "test"))
    rebuild_parser.add_argument("--yes", action="store_true")

    ingest_parser = commands.add_parser("ingest-policies")
    ingest_parser.add_argument("--target", required=True, choices=("dev", "test"))
    ingest_parser.add_argument("--embedder", required=True, choices=("minilm", "bge"))

    agent_eval_parser = commands.add_parser("eval-agent")
    agent_eval_parser.add_argument("--runs")
    agent_eval_parser.add_argument("--report-dir")

    intent_eval_parser = commands.add_parser("eval-intent")
    intent_eval_parser.add_argument("--report-dir")

    stateset_parser = commands.add_parser("eval-stateset")
    stateset_parser.add_argument("--report-dir")

    eval_parser = commands.add_parser("eval-rag")
    eval_parser.add_argument("--report-dir")

    return parser


def _report_dir(args: argparse.Namespace) -> list[str]:
    return ["--report-dir", args.report_dir] if args.report_dir else []


def plan_commands(args: argparse.Namespace) -> list[list[str]]:
    """Describe commands as argv so paths and arguments stay shell independent."""
    command = args.command
    if command == "setup":
        return [["uv", "sync"]]
    if command == "format":
        return [["uv", "run", "ruff", "format", "."]]
    if command == "lint":
        return [["uv", "run", "ruff", "check", "."]]
    if command == "typecheck":
        return [["uv", "run", "mypy"]]
    if command == "test":
        planned = ["uv", "run", "pytest"]
        if args.unit:
            planned.extend(["-m", "not integration and not slow and not model"])
        elif args.integration:
            planned.extend(["-m", "integration"])
        elif args.model:
            planned.extend(["-m", "model"])
        else:
            planned.extend(["-m", DEFAULT_TEST_MARKERS])
        return [planned]
    if command == "check":
        return [
            ["uv", "run", "ruff", "format", "--check", "."],
            ["uv", "run", "ruff", "check", "."],
            ["uv", "run", "mypy"],
            ["uv", "run", "pytest", "-m", DEFAULT_TEST_MARKERS],
        ]
    if command == "db-roles":
        return [["uv", "run", "python", "-m", "relayops.db.roles", "--target", args.target]]
    if command == "migrate":
        return [["uv", "run", "alembic", "-x", f"target={args.target}", "upgrade", "head"]]
    if command == "rebuild-db":
        planned = ["uv", "run", "python", "-m", "relayops.data.rebuild", "--target", args.target]
        if args.yes:
            planned.append("--yes")
        return [planned]
    if command == "ingest-policies":
        return [
            ["uv", "run", "python", "-m", "relayops.ingestion.ingest"]
            + ["--target", args.target, "--embedder", args.embedder]
        ]
    if command == "eval-rag":
        return [["uv", "run", "python", "-m", "relayops.rag.evaluate", *_report_dir(args)]]
    if command == "train-intent":
        return [
            ["uv", "run", "python", "-m", "relayops.ml.experiment"]
            + (["--quick"] if args.quick else [])
            + (["--allow-cpu"] if args.allow_cpu else [])
            + _report_dir(args)
        ]
    if command == "gpu-check":
        return [["uv", "run", "python", "-m", "relayops.ml.gpu_check"]]
    if command == "db-check":
        return [["uv", "run", "python", "-m", "relayops.db.check"]]
    if command == "api":
        return [["uv", "run", "uvicorn", "--factory", "relayops.api.main:build_app"]]
    if command == "data-download":
        return [["uv", "run", "python", "-m", "relayops.data.banking77"]]
    if command == "demo":
        return [["uv", "run", "python", "-m", "relayops.demo.phase1"]]
    if command == "rag-models":
        return [["uv", "run", "python", "-m", "relayops.rag.download"]]
    if command == "mcp-server":
        return [["uv", "run", "python", "-m", "relayops.mcp_server.launch"]]
    if command == "demo-approval":
        return [["uv", "run", "python", "-m", "relayops.demo.phase5"]]
    if command == "demo-agent":
        report = ["--report", args.report] if args.report else []
        return [["uv", "run", "python", "-m", "relayops.demo.phase6", *report]]
    if command == "eval-agent":
        runs = ["--runs", args.runs] if args.runs else []
        module = "relayops.evaluation.agent_eval"
        return [["uv", "run", "python", "-m", module, *runs, *_report_dir(args)]]
    if command == "eval-intent":
        module = "relayops.evaluation.intent_eval"
        return [["uv", "run", "python", "-m", module, *_report_dir(args)]]
    if command == "eval-stateset":
        module = "relayops.evaluation.stateset"
        return [["uv", "run", "python", "-m", module, *_report_dir(args)]]
    if command == "web-setup":
        browser = [[*WEB, "exec", "--", "playwright", "install", "chromium"]]
        return [[*WEB, "ci"], *(browser if args.browser else [])]
    if command == "web-dev":
        return [[*WEB, "run", "dev"]]
    if command == "web-check":
        return [[*WEB, "run", step] for step in WEB_CHECKS]
    if command == "web-e2e":
        return [[*WEB, "run", "e2e"]]
    if command == "web-types":
        return [
            ["uv", "run", "python", "-m", "relayops.api.schema", "apps/web/openapi.json"],
            [*WEB, "run", "types"],
        ]
    raise ValueError(f"Unsupported command: {command}")


def build_env(base: dict[str, str]) -> dict[str, str]:
    """Keep uv-managed environments outside the synchronized project folder."""
    env = base.copy()
    if "UV_PROJECT_ENVIRONMENT" not in env:
        env["UV_PROJECT_ENVIRONMENT"] = str(Path.home() / ".relayops" / "venv")
    env.setdefault("HF_HOME", str(Path.home() / ".relayops" / "hf"))
    env.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    # The uv installer puts uv here; shells opened before the install don't have it on PATH.
    uv_dir = str(Path.home() / ".local" / "bin")
    env["PATH"] = os.pathsep.join([uv_dir, env.get("PATH", "")])
    return env


def write_env_if_absent(example: Path, target: Path) -> bool:
    """Create local credentials once, preserving any existing user configuration."""
    if target.exists():
        return False

    empty_password_lines = {f"{key}=" for key in PASSWORD_KEYS}
    lines = [
        f"{line}{secrets.token_urlsafe(32)}" if line.strip() in empty_password_lines else line
        for line in example.read_text(encoding="utf-8").splitlines()
    ]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    """Run planned commands and stop as soon as one fails."""
    args = build_parser().parse_args(argv)
    if args.command == "setup" and (ROOT / ".env.example").exists():
        write_env_if_absent(ROOT / ".env.example", ROOT / ".env")
    env = build_env(dict(os.environ))
    for name, *arguments in plan_commands(args):
        program = shutil.which(name, path=env["PATH"])
        if program is None:
            print(f"{name} was not found. Install it: {WHERE_TO_GET[name]}", file=sys.stderr)
            return 127
        result = subprocess.run([program, *arguments], env=env, cwd=ROOT, check=False)
        if result.returncode != 0:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

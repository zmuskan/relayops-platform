import os
import subprocess
from pathlib import Path

import pytest

import tasks


def test_check_runs_format_check_lint_typecheck_then_tests() -> None:
    args = tasks.build_parser().parse_args(["check"])

    assert tasks.plan_commands(args) == [
        ["uv", "run", "ruff", "format", "--check", "."],
        ["uv", "run", "ruff", "check", "."],
        ["uv", "run", "mypy"],
        ["uv", "run", "pytest", "-m", "not slow and not model"],
    ]


def test_unit_flag_excludes_integration() -> None:
    args = tasks.build_parser().parse_args(["test", "--unit"])

    assert args_marker(tasks.plan_commands(args)[0]) == [
        "-m",
        "not integration and not slow and not model",
    ]


def args_marker(command: list[str]) -> list[str]:
    marker_index = command.index("-m")
    return command[marker_index : marker_index + 2]


def test_migrate_requires_target() -> None:
    with pytest.raises(SystemExit):
        tasks.build_parser().parse_args(["migrate"])


def test_migrate_passes_target_to_alembic() -> None:
    args = tasks.build_parser().parse_args(["migrate", "--target", "test"])

    command = tasks.plan_commands(args)[0]
    assert command[command.index("-x") : command.index("-x") + 2] == [
        "-x",
        "target=test",
    ]


def test_ingest_policies_passes_target_and_embedder() -> None:
    args = tasks.build_parser().parse_args(
        ["ingest-policies", "--target", "test", "--embedder", "bge"]
    )

    assert tasks.plan_commands(args) == [
        [
            "uv",
            "run",
            "python",
            "-m",
            "relayops.ingestion.ingest",
            "--target",
            "test",
            "--embedder",
            "bge",
        ]
    ]


def test_ingest_policies_requires_known_embedder() -> None:
    with pytest.raises(SystemExit):
        tasks.build_parser().parse_args(
            ["ingest-policies", "--target", "dev", "--embedder", "other"]
        )


def test_eval_rag_runs_evaluate_module() -> None:
    plain = tasks.plan_commands(tasks.build_parser().parse_args(["eval-rag"]))

    assert plain == [["uv", "run", "python", "-m", "relayops.rag.evaluate"]]


def test_evaluations_can_write_to_a_separate_report_folder() -> None:
    parser = tasks.build_parser()

    rag = tasks.plan_commands(parser.parse_args(["eval-rag", "--report-dir", "reports/x"]))
    intent = tasks.plan_commands(
        parser.parse_args(["train-intent", "--allow-cpu", "--report-dir", "reports/x"])
    )

    assert rag[0][-2:] == ["--report-dir", "reports/x"]
    assert intent[0][-3:] == ["--allow-cpu", "--report-dir", "reports/x"]


def test_eval_rag_offers_no_llm_flag_until_generation_evaluation_exists() -> None:
    with pytest.raises(SystemExit):
        tasks.build_parser().parse_args(["eval-rag", "--with-llm"])


def test_commands_are_lists_not_shell_strings() -> None:
    parser = tasks.build_parser()
    cases = [
        ["setup"],
        ["format"],
        ["lint"],
        ["typecheck"],
        ["test"],
        ["test", "--unit"],
        ["test", "--integration"],
        ["check"],
        ["db-roles", "--target", "dev"],
        ["db-roles", "--target", "test"],
        ["migrate", "--target", "dev"],
        ["migrate", "--target", "test"],
        ["db-check"],
        ["demo"],
        ["api"],
        ["mcp-server"],
        ["rag-models"],
        ["demo-approval"],
        ["demo-agent"],
        ["demo-agent", "--report", "reports/x.md"],
    ]

    for case in cases:
        commands = tasks.plan_commands(parser.parse_args(case))
        for command in commands:
            assert isinstance(command, list)
            for part in command:
                assert isinstance(part, str)
                assert " " not in part or part.startswith("not ")  # pytest marker expressions


def test_env_sets_external_venv_when_unset() -> None:
    env = tasks.build_env({})

    assert env["UV_PROJECT_ENVIRONMENT"].endswith((".relayops\\venv", ".relayops/venv"))


def test_existing_venv_env_var_wins() -> None:
    env = tasks.build_env({"UV_PROJECT_ENVIRONMENT": "custom-env"})

    assert env["UV_PROJECT_ENVIRONMENT"] == "custom-env"


def test_setup_generates_env_with_random_role_passwords(tmp_path: Path) -> None:
    keys = [
        "RELAYOPS_RELAY_APP_PASSWORD",
        "RELAYOPS_RELAY_READONLY_PASSWORD",
        "RELAYOPS_RELAY_TOOLS_PASSWORD",
        "RELAYOPS_RELAY_APPROVER_PASSWORD",
    ]
    example = tmp_path / ".env.example"
    target = tmp_path / ".env"
    example.write_text("\n".join(f"{key}=" for key in keys), encoding="utf-8")

    assert tasks.write_env_if_absent(example, target) is True
    values = [
        line.split("=", maxsplit=1)[1] for line in target.read_text(encoding="utf-8").splitlines()
    ]
    assert len(set(values)) == 4
    assert all(len(value) >= 40 for value in values)


def test_write_env_if_absent_never_overwrites(tmp_path: Path) -> None:
    example = tmp_path / ".env.example"
    target = tmp_path / ".env"
    example.write_text("RELAYOPS_RELAY_APP_PASSWORD=\n", encoding="utf-8")
    original = b"KEEP=exact bytes\r\n"
    target.write_bytes(original)

    assert tasks.write_env_if_absent(example, target) is False
    assert target.read_bytes() == original


def test_build_env_adds_uv_install_dir_to_path() -> None:
    env = tasks.build_env({"PATH": r"C:\other"})

    assert env["PATH"].split(os.pathsep)[0] == str(Path.home() / ".local" / "bin")


def test_main_reports_missing_uv(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("tasks.shutil.which", lambda *_args, **_kwargs: None)

    assert tasks.main(["lint"]) == 127
    assert "uv was not found" in capsys.readouterr().err


def test_api_command_runs_uvicorn_factory() -> None:
    args = tasks.build_parser().parse_args(["api"])

    assert tasks.plan_commands(args) == [
        ["uv", "run", "uvicorn", "--factory", "relayops.api.main:build_app"]
    ]


def test_data_download_runs_banking77_module() -> None:
    args = tasks.build_parser().parse_args(["data-download"])

    assert tasks.plan_commands(args) == [["uv", "run", "python", "-m", "relayops.data.banking77"]]


def test_rebuild_db_command_passes_flags() -> None:
    parser = tasks.build_parser()
    base = ["uv", "run", "python", "-m", "relayops.data.rebuild", "--target", "dev"]

    assert tasks.plan_commands(parser.parse_args(["rebuild-db", "--target", "dev"])) == [base]
    assert tasks.plan_commands(parser.parse_args(["rebuild-db", "--target", "dev", "--yes"])) == [
        [*base, "--yes"]
    ]
    with pytest.raises(SystemExit):
        parser.parse_args(["rebuild-db"])


def test_main_runs_commands_from_repo_root(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_run(*_args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(kwargs)
        return subprocess.CompletedProcess([], 0)

    monkeypatch.setattr("tasks.shutil.which", lambda *_a, **_k: "uv")
    monkeypatch.setattr("tasks.subprocess.run", fake_run)

    assert tasks.main(["lint"]) == 0
    assert calls[0]["cwd"] == tasks.ROOT


def test_build_env_sets_hf_home_outside_repo() -> None:
    env = tasks.build_env({})

    assert env["HF_HOME"] == str(Path.home() / ".relayops" / "hf")
    assert env["MLFLOW_DISABLE_AGENT_HINT"] == "1"


def test_build_env_keeps_existing_hf_home() -> None:
    assert tasks.build_env({"HF_HOME": "X"})["HF_HOME"] == "X"


def test_train_intent_command() -> None:
    plain = tasks.plan_commands(tasks.build_parser().parse_args(["train-intent"]))
    quick = tasks.plan_commands(tasks.build_parser().parse_args(["train-intent", "--quick"]))

    assert plain == [["uv", "run", "python", "-m", "relayops.ml.experiment"]]
    assert quick == [["uv", "run", "python", "-m", "relayops.ml.experiment", "--quick"]]


def test_gpu_check_command() -> None:
    args = tasks.build_parser().parse_args(["gpu-check"])

    assert tasks.plan_commands(args) == [["uv", "run", "python", "-m", "relayops.ml.gpu_check"]]


def test_test_model_flag() -> None:
    args = tasks.build_parser().parse_args(["test", "--model"])

    assert tasks.plan_commands(args) == [["uv", "run", "pytest", "-m", "model"]]


def test_check_excludes_slow_and_model() -> None:
    commands = tasks.plan_commands(tasks.build_parser().parse_args(["check"]))

    assert commands[-1] == ["uv", "run", "pytest", "-m", "not slow and not model"]


WEB = ["npm", "--prefix", "apps/web"]


def planned(*argv: str) -> list[list[str]]:
    return tasks.plan_commands(tasks.build_parser().parse_args(list(argv)))


def test_web_setup_installs_exactly_the_locked_packages() -> None:
    assert planned("web-setup") == [[*WEB, "ci"]]


def test_web_setup_downloads_a_browser_only_on_request() -> None:
    assert planned("web-setup", "--browser")[1:] == [
        [*WEB, "exec", "--", "playwright", "install", "chromium"]
    ]


def test_web_check_covers_format_lint_types_drift_tests_and_build() -> None:
    assert planned("web-check") == [
        [*WEB, "run", step]
        for step in ("format:check", "lint", "typecheck", "types:check", "test", "build")
    ]


def test_web_types_writes_the_schema_before_the_types() -> None:
    first, second = planned("web-types")

    assert first[:5] == ["uv", "run", "python", "-m", "relayops.api.schema"]
    assert second == [*WEB, "run", "types"]


@pytest.mark.parametrize("command", ["web-dev", "web-e2e"])
def test_web_commands_run_one_script(command: str) -> None:
    assert planned(command) == [[*WEB, "run", command.removeprefix("web-")]]


def test_a_missing_program_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("tasks.shutil.which", lambda *_, **__: None)

    assert tasks.main(["web-dev"]) == 127
    assert "npm was not found" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("command", "module"),
    [
        ("eval-agent", "relayops.evaluation.agent_eval"),
        ("eval-intent", "relayops.evaluation.intent_eval"),
        ("eval-stateset", "relayops.evaluation.stateset"),
    ],
)
def test_evaluations_take_a_report_folder(command: str, module: str) -> None:
    [planned_command] = planned(command, "--report-dir", "/tmp/x")

    assert planned_command[:5] == ["uv", "run", "python", "-m", module]
    assert planned_command[-2:] == ["--report-dir", "/tmp/x"]


def test_eval_agent_passes_the_number_of_runs_on() -> None:
    assert planned("eval-agent", "--runs", "1")[0][-2:] == ["--runs", "1"]

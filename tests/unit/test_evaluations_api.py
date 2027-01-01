"""GET /evaluations shows the saved reports as they are, and says so if one is broken."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from relayops.api.app import create_app
from relayops.api.evaluations import REPO_ROOT, REPORTS, evaluation_routes


def client(root: Path = REPO_ROOT) -> TestClient:
    return TestClient(
        create_app(lambda: None, None, evaluation_routes(root)), base_url="http://localhost"
    )


def test_every_listed_report_is_served() -> None:
    found = client().get("/evaluations").json()["evaluations"]

    assert [e["report_path"] for e in found] == [r.path for r in REPORTS]
    assert all(e["configurations"] and e["git_commit"] for e in found)
    assert len({e["id"] for e in found}) == len(found)


def test_intent_numbers_are_the_saved_ones() -> None:
    saved = json.loads((REPO_ROOT / "reports/phase3/intent_comparison.json").read_text("utf-8"))
    found = client().get("/evaluations", params={"kind": "intent"}).json()["evaluations"]
    [run] = [e for e in found if e["report_path"] == "reports/phase3/intent_comparison.json"]

    [chosen] = [c for c in run["configurations"] if c["selected"]]
    [model] = [m for m in saved["models"] if m["name"] == saved["selected"]]
    assert chosen["metrics"]["test_macro_f1"] == model["test_macro_f1"]
    assert run["facts"]["scenario_tickets_correct"] == 9
    assert run["finished_at"].startswith("2026-11-22")


def test_retrieval_reports_carry_no_invented_date() -> None:
    found = client().get("/evaluations", params={"kind": "retrieval"}).json()["evaluations"]

    assert [e["finished_at"] for e in found] == [None, None]
    for run in found:
        [chosen] = [c for c in run["configurations"] if c["selected"] and c["split"] == "test"]
        assert chosen["name"] == "minilm · hybrid_rerank"
        assert round(chosen["metrics"]["recall@5"], 3) == 0.938


@pytest.mark.parametrize(
    ("kind", "name"), [("agent", "agent_scenarios"), ("regression", "regression_suite")]
)
def test_agent_results_are_the_saved_ones_and_say_the_model_was_scripted(
    kind: str, name: str
) -> None:
    saved = json.loads((REPO_ROOT / f"reports/phase8/{name}.json").read_text("utf-8"))
    [run] = client().get("/evaluations", params={"kind": kind}).json()["evaluations"]

    assert run["facts"]["mean_pass_rate"] == saved["summary"]["mean_pass_rate"]
    assert run["facts"]["unsafe_attempts"] == saved["summary"]["unsafe_attempts"]
    assert sum(c["metrics"]["scenarios"] for c in run["configurations"]) == len(saved["scenarios"])
    assert "scripted" in run["notes"][0]


def test_generated_answers_have_no_saved_run() -> None:
    found = client().get("/evaluations", params={"kind": "rag_answer"}).json()

    assert found == {"evaluations": []}


@pytest.mark.parametrize("content", [None, "not json", "{}", "[]"])
def test_a_broken_report_is_an_error_that_names_it(tmp_path: Path, content: str | None) -> None:
    for report in REPORTS:
        target = tmp_path / report.path
        target.parent.mkdir(parents=True, exist_ok=True)
        if content is not None:
            target.write_text(content, encoding="utf-8")

    response = client(tmp_path).get("/evaluations")

    assert response.status_code == 500
    assert response.json() == {"detail": f"saved report cannot be read: {REPORTS[0].path}"}


@pytest.mark.parametrize("change", [{"mean_pass_rate": None}, {"groups": [1]}])
def test_a_report_with_a_wrong_value_is_named(tmp_path: Path, change: dict[str, object]) -> None:
    shutil.copytree(REPO_ROOT / "reports", tmp_path / "reports")
    path = tmp_path / "reports/phase8/agent_scenarios.json"
    report = json.loads(path.read_text("utf-8"))
    report["summary"] |= change
    path.write_text(json.dumps(report), encoding="utf-8")

    response = client(tmp_path).get("/evaluations")

    assert response.json() == {
        "detail": "saved report cannot be read: reports/phase8/agent_scenarios.json"
    }


def test_unknown_kind_is_refused() -> None:
    assert client().get("/evaluations", params={"kind": "nonsense"}).status_code == 422

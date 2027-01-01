"""GET /evaluations shows the saved reports as they are, and says so if one is broken."""

import json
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


@pytest.mark.parametrize("kind", ["agent", "regression", "rag_answer"])
def test_kinds_without_a_saved_run_are_empty(kind: str) -> None:
    assert client().get("/evaluations", params={"kind": kind}).json() == {"evaluations": []}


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


def test_unknown_kind_is_refused() -> None:
    assert client().get("/evaluations", params={"kind": "nonsense"}).status_code == 422

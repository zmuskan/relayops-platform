import json
from dataclasses import replace
from pathlib import Path

from relayops.ml.report import (
    AuditRow,
    ComparisonResults,
    DataSummary,
    ErrorRow,
    ModelResult,
    RunInfo,
    ScenarioRow,
    ThresholdReport,
    render_comparison,
    write_reports,
)


def _model(name: str, seed: int = 0, gpu: bool = False) -> ModelResult:
    return ModelResult(
        name=name,
        seed=seed,
        mlflow_run_id="child",
        train_seconds=1.5,
        temperature=1.7,
        temperature_on_bound=False,
        val_macro_f1=0.9,
        test_accuracy=0.91,
        test_macro_f1=0.905,
        test_weighted_f1=0.906,
        test_dedup_macro_f1=0.904,
        ece_before=0.08,
        ece_after=0.02,
        latency_cpu_p50_ms=3.0,
        latency_cpu_p95_ms=4.0,
        latency_gpu_p50_ms=2.0 if gpu else None,
        latency_gpu_p95_ms=2.5 if gpu else None,
    )


def fake_results() -> ComparisonResults:
    scenarios = [
        ScenarioRow(
            f"ticket {i}", "failed_transfer", "intent_a", "failed_transfer", 0.9, False, i < 7
        )
        for i in range(10)
    ]
    models = [_model("tfidf_logreg"), _model("finetuned_minilm", seed=2, gpu=True)]
    return ComparisonResults(
        quick=False,
        data=DataSummary(77, 8000, 1000, 1003, 3080, 3073, 900, 400, 10, 20261122, {"b": "rev"}),
        models=models,
        m4_seeds=[_model("finetuned_minilm", seed=s, gpu=True) for s in (0, 1, 2)],
        m4_summary={"val_macro_f1": {"mean": 0.9, "std": 0.01}},
        selected="finetuned_minilm",
        selected_seed=2,
        threshold=ThresholdReport(0.5, "highest threshold", 0.95, 0.94, 0.8, 0.7, 0.9, 0.85),
        workflow_accuracy=0.97,
        scenarios=scenarios,
        confusions=[("a", "b", 3)],
        worst_recall=[("a", 0.5)],
        errors_sample=[ErrorRow("bad text", "a", "b", 0.6)],
        audit=[AuditRow("oos text", 0.99)],
        run=RunInfo("abc123", "2026-11-22T00:00:00+00:00", "parent", 12.0, {"numpy": "2.0"}),
    )


def test_report_renders_all_sections() -> None:
    text = render_comparison(fake_results())

    for heading in (
        "## Data and splits",
        "## Model comparison",
        "## Fine-tuned MiniLM across seeds",
        "## Selection decision",
        "## Threshold for the selected model",
        "## Workflow-level accuracy",
        "## Scenario tickets",
        "## Top-10 confusions",
        "## Per-class recall, worst 10",
        "## Hand audit",
        "## Attribution",
    ):
        assert heading in text
    assert "CC BY 3.0" in text
    assert "seeded, not bit-identical" in text
    assert "3 test texts also appear in train" not in text  # 3080 - 3073 = 7
    assert "7 test texts also appear in train" in text


def test_report_marks_selected_model() -> None:
    text = render_comparison(fake_results())

    selected_lines = [line for line in text.splitlines() if "(selected)" in line]
    assert len(selected_lines) == 1
    assert "finetuned_minilm" in selected_lines[0]


def test_report_shows_scenarios_as_k_of_10() -> None:
    text = render_comparison(fake_results())

    assert "Correct workflow: 7/10" in text
    assert "%" not in text.split("## Scenario tickets")[1].split("## Top-10")[0]


def test_report_flags_missing_threshold() -> None:
    results = fake_results()
    results = replace(
        results, threshold=replace(results.threshold, threshold=None, test_coverage=None)
    )

    assert "No usable threshold" in render_comparison(results)


def test_write_reports_writes_three_files_with_lf(tmp_path: Path) -> None:
    write_reports(fake_results(), tmp_path)

    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["errors_sample.md", "intent_comparison.json", "intent_comparison.md"]
    assert b"\r" not in (tmp_path / "intent_comparison.md").read_bytes()
    assert json.loads((tmp_path / "intent_comparison.json").read_text())["selected"] == (
        "finetuned_minilm"
    )

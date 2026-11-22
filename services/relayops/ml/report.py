"""Result records for the intent experiment and their Markdown / JSON rendering.

Everything here is pure data in, text out: no model, no clock, no MLflow. Every number
printed comes from a `ComparisonResults` that the experiment runner filled from a real run.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from relayops.data import clinc
from relayops.ml.calibration import SELECTION_F1_TIE

REPORT_FILE = "intent_comparison.md"
JSON_FILE = "intent_comparison.json"
ERRORS_FILE = "errors_sample.md"
TEXT_LIMIT = 90  # characters of a ticket text shown in a table cell


@dataclass(frozen=True)
class DataSummary:
    n_labels: int
    fit: int
    calib: int
    val: int
    test: int
    test_dedup: int
    ood_tune: int
    ood_heldout: int
    scenarios: int
    split_seed: int
    revisions: dict[str, str]


@dataclass(frozen=True)
class ModelResult:
    name: str
    seed: int
    mlflow_run_id: str
    train_seconds: float
    temperature: float
    temperature_on_bound: bool
    val_macro_f1: float
    test_accuracy: float
    test_macro_f1: float
    test_weighted_f1: float
    test_dedup_macro_f1: float
    ece_before: float  # on test, T = 1
    ece_after: float  # on test, calib-fitted T
    latency_cpu_p50_ms: float
    latency_cpu_p95_ms: float
    latency_gpu_p50_ms: float | None
    latency_gpu_p95_ms: float | None


@dataclass(frozen=True)
class ThresholdReport:
    threshold: float | None
    note: str
    val_coverage: float
    test_coverage: float | None
    ood_rejection_tune: float
    ood_rejection_heldout: float | None
    auroc_tune: float
    auroc_heldout: float


@dataclass(frozen=True)
class ScenarioRow:
    text: str
    expected_workflow: str
    predicted_intent: str
    predicted_workflow: str
    confidence: float
    uncertain: bool
    correct: bool  # predicted workflow equals the expected workflow


@dataclass(frozen=True)
class ErrorRow:
    text: str
    true_intent: str
    predicted_intent: str
    confidence: float


@dataclass(frozen=True)
class AuditRow:
    text: str
    confidence: float


@dataclass(frozen=True)
class RunInfo:
    git_commit: str
    created_at: str
    mlflow_run_id: str
    wall_seconds: float
    library_versions: dict[str, str]


@dataclass(frozen=True)
class ComparisonResults:
    quick: bool
    data: DataSummary
    models: list[ModelResult]  # M4 entry is its best-on-val seed
    m4_seeds: list[ModelResult]
    m4_summary: dict[str, dict[str, float]]  # metric -> {"mean", "std"}
    selected: str
    selected_seed: int
    threshold: ThresholdReport
    workflow_accuracy: float  # selected model, test
    scenarios: list[ScenarioRow]
    confusions: list[tuple[str, str, int]]
    worst_recall: list[tuple[str, float]]
    errors_sample: list[ErrorRow]
    audit: list[AuditRow]
    run: RunInfo


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _f(value: float | None, digits: int = 4) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _cell(text: str) -> str:
    """Escape a text for a Markdown table cell and keep it short."""
    clean = text.replace("|", "\\|").replace("\n", " ")
    return clean if len(clean) <= TEXT_LIMIT else clean[: TEXT_LIMIT - 3] + "..."


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return [*lines, ""]


def _data_section(r: ComparisonResults) -> list[str]:
    d = r.data
    rows = [
        ["fit", str(d.fit)],
        ["calib", str(d.calib)],
        ["val", str(d.val)],
        ["test (official)", str(d.test)],
        ["test minus train duplicates", str(d.test_dedup)],
        ["OOD tune", str(d.ood_tune)],
        ["OOD held-out", str(d.ood_heldout)],
        ["scenario tickets", str(d.scenarios)],
    ]
    return [
        "## Data and splits",
        "",
        f"- Labels: {d.n_labels}. Split seed: {d.split_seed}.",
        *(f"- Revision {name}: {rev}" for name, rev in sorted(d.revisions.items())),
        "- Leakage control: BANKING77 train is split stratified and grouped by case/space-folded "
        "text, so fit, calib and val share no text. `calib` fits temperature only; `val` selects "
        "the model and the threshold only; the official test set is evaluated for every model "
        "and never used to choose anything.",
        f"- {d.test - d.test_dedup} test texts also appear in train; test metrics are reported "
        "on the full test and on test minus those texts.",
        "",
        *_table(["Part", "Rows"], rows),
    ]


def _model_label(m: ModelResult) -> str:
    return f"{m.name} (seed {m.seed})" if m.name == "finetuned_minilm" else m.name


def _models_section(r: ComparisonResults) -> list[str]:
    rows = []
    for m in r.models:
        mark = " **(selected)**" if m.name == r.selected else ""
        gpu = (
            "n/a"
            if m.latency_gpu_p50_ms is None
            else f"{_f(m.latency_gpu_p50_ms, 2)} / {_f(m.latency_gpu_p95_ms, 2)}"
        )
        rows.append(
            [
                _model_label(m) + mark,
                _f(m.val_macro_f1),
                _f(m.test_accuracy),
                _f(m.test_macro_f1),
                _f(m.test_weighted_f1),
                _f(m.test_dedup_macro_f1),
                f"{_f(m.ece_before)} / {_f(m.ece_after)}",
                f"{_f(m.temperature, 3)}"
                + (" (ON SEARCH BOUND)" if m.temperature_on_bound else ""),
                f"{_f(m.latency_cpu_p50_ms, 2)} / {_f(m.latency_cpu_p95_ms, 2)}",
                gpu,
                _f(m.train_seconds, 1),
            ]
        )
    header = [
        "Model",
        "Val macro F1",
        "Test acc",
        "Test macro F1",
        "Test weighted F1",
        "Test-dedup macro F1",
        "ECE before / after (test)",
        "T",
        "CPU p50 / p95 ms",
        "GPU p50 / p95 ms",
        "Train s",
    ]
    return [
        "## Model comparison",
        "",
        "Latency: one text at a time, 10 warm-up calls, 200 timed calls over the first 200 "
        "val texts, 4 CPU threads. GPU latency only where the model ran on a GPU.",
        "",
        *_table(header, rows),
    ]


def _m4_section(r: ComparisonResults) -> list[str]:
    if not r.m4_seeds:
        return []
    seeds = ", ".join(str(m.seed) for m in r.m4_seeds)
    rows = [
        [
            metric,
            f"{stats['mean']:.4f} +/- {stats['std']:.4f}",
        ]
        for metric, stats in r.m4_summary.items()
    ]
    per_seed = [
        [str(m.seed), _f(m.val_macro_f1), _f(m.test_accuracy), _f(m.test_macro_f1)]
        for m in r.m4_seeds
    ]
    selected_m4 = next(m for m in r.models if m.name == "finetuned_minilm")
    return [
        "## Fine-tuned MiniLM across seeds",
        "",
        f"Seeds: {seeds}. Mean +/- sample standard deviation. The table above shows seed "
        f"{selected_m4.seed}, the best on val (best-of-seeds on val is mildly optimistic, so "
        "the mean is shown next to it).",
        "",
        *_table(["Metric", "Mean +/- std"], rows),
        *_table(["Seed", "Val macro F1", "Test acc", "Test macro F1"], per_seed),
    ]


def _selection_section(r: ComparisonResults) -> list[str]:
    best = max(m.val_macro_f1 for m in r.models)
    tied = [m.name for m in r.models if best - m.val_macro_f1 < SELECTION_F1_TIE]
    return [
        "## Selection decision",
        "",
        f"Rule: highest val macro F1; models within {SELECTION_F1_TIE} of the best are tied and "
        "the lowest p95 CPU latency wins.",
        f"- Within the tie band: {', '.join(tied)}",
        f"- Selected: **{r.selected}** (seed {r.selected_seed})",
        "",
    ]


def _threshold_section(r: ComparisonResults) -> list[str]:
    t = r.threshold
    rows = [
        ["Threshold (calibrated confidence)", _f(t.threshold)],
        ["Val in-domain coverage", _pct(t.val_coverage)],
        ["Test in-domain coverage", _pct(t.test_coverage)],
        ["OOD rejection, tune set", _pct(t.ood_rejection_tune)],
        ["OOD rejection, held-out set", _pct(t.ood_rejection_heldout)],
        ["AUROC in-domain vs OOD, val vs tune", _f(t.auroc_tune)],
        ["AUROC in-domain vs OOD, test vs held-out", _f(t.auroc_heldout)],
    ]
    degenerate = ["", "**No usable threshold: every text would be treated as confident.**"]
    return [
        f"## Threshold for the selected model ({r.selected})",
        "",
        f"Rule: highest threshold keeping val coverage at or above 95%. Result: {t.note}.",
        *(degenerate if t.threshold is None else []),
        "",
        *_table(["Measure", "Value"], rows),
    ]


def _workflow_section(r: ComparisonResults) -> list[str]:
    return [
        "## Workflow-level accuracy",
        "",
        f"Selected model on the official test set: {_pct(r.workflow_accuracy)} of predictions "
        "land in the correct workflow, even when the exact intent differs.",
        "",
    ]


def _scenario_section(r: ComparisonResults) -> list[str]:
    hits = sum(row.correct for row in r.scenarios)
    rows = [
        [
            _cell(row.text),
            row.expected_workflow,
            row.predicted_intent,
            row.predicted_workflow,
            _f(row.confidence),
            "yes" if row.uncertain else "no",
            "yes" if row.correct else "no",
        ]
        for row in r.scenarios
    ]
    header = [
        "Ticket text",
        "Expected workflow",
        "Predicted intent",
        "Predicted workflow",
        "Confidence",
        "Uncertain",
        "Workflow correct",
    ]
    return [
        "## Scenario tickets",
        "",
        f"Correct workflow: {hits}/{len(r.scenarios)} (ten hand-built tickets; no percentage "
        "claim is made from so few).",
        "",
        *_table(header, rows),
    ]


def _confusion_section(r: ComparisonResults) -> list[str]:
    confusions = [[t, p, str(n)] for t, p, n in r.confusions]
    worst = [[label, _pct(recall)] for label, recall in r.worst_recall]
    return [
        "## Top-10 confusions (selected model, test)",
        "",
        *_table(["True", "Predicted", "Count"], confusions),
        "## Per-class recall, worst 10 (selected model, test)",
        "",
        *_table(["Intent", "Recall"], worst),
    ]


def _audit_section(r: ComparisonResults) -> list[str]:
    rows = [[str(i), _cell(a.text), _f(a.confidence), ""] for i, a in enumerate(r.audit, 1)]
    return [
        "## Hand audit: highest-confidence OOD tune texts",
        "",
        "The 20 out-of-domain tune texts the selected model is most confident about. Each is "
        "checked by hand for being a genuine banking request. The held-out set is never filtered.",
        "",
        *_table(["#", "Text", "Confidence", "Genuinely banking? (fill in)"], rows),
        "Genuine banking requests among the 20: _to be filled in after review_",
        "",
    ]


def _run_section(r: ComparisonResults) -> list[str]:
    run = r.run
    versions = ", ".join(f"{k} {v}" for k, v in sorted(run.library_versions.items()))
    return [
        "## Run details",
        "",
        f"- Git commit: {run.git_commit}",
        f"- Created: {run.created_at}",
        f"- MLflow run: {run.mlflow_run_id}",
        f"- Wall time: {run.wall_seconds:.0f} s",
        f"- Libraries: {versions}",
        "- Runs are seeded, not bit-identical: GPU kernels are not fully deterministic, so a "
        "rerun can differ in the last digits.",
        "",
        "## Attribution",
        "",
        f"Out-of-domain texts: {clinc.ATTRIBUTION}",
        "In-domain data: BANKING77 (PolyAI), licence CC BY 4.0.",
        "",
    ]


def render_comparison(results: ComparisonResults) -> str:
    title = "# Intent classification comparison" + (" (QUICK SMOKE RUN)" if results.quick else "")
    sections = [
        [title, ""],
        _data_section(results),
        _models_section(results),
        _m4_section(results),
        _selection_section(results),
        _threshold_section(results),
        _workflow_section(results),
        _scenario_section(results),
        _confusion_section(results),
        [
            "## Sampled errors",
            "",
            f"{len(results.errors_sample)} seeded-random test errors of the selected model are "
            f"listed in `{ERRORS_FILE}`.",
            "",
        ],
        _audit_section(results),
        _run_section(results),
    ]
    return "\n".join(line for section in sections for line in section)


def render_errors(results: ComparisonResults) -> str:
    rows = [
        [_cell(e.text), e.true_intent, e.predicted_intent, _f(e.confidence)]
        for e in results.errors_sample
    ]
    return "\n".join(
        [
            f"# Sampled errors ({results.selected}, test)",
            "",
            "Seeded random sample of misclassified official-test texts.",
            "",
            *_table(["Text", "True intent", "Predicted intent", "Confidence"], rows),
        ]
    )


def write_reports(results: ComparisonResults, out_dir: Path) -> None:
    """Write the three report files; LF newlines so Windows and CI produce identical bytes."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {
        REPORT_FILE: render_comparison(results),
        JSON_FILE: json.dumps(asdict(results), indent=2) + "\n",
        ERRORS_FILE: render_errors(results),
    }
    for name, content in files.items():
        (out_dir / name).write_text(content, encoding="utf-8", newline="\n")

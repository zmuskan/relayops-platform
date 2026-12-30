"""Train, calibrate, compare and report the intent models (python -m relayops.ml.experiment).

`execute` is the whole experiment with every dependency passed in (data, model builders,
tracker, output folders), so tests run it with fake models. `run` wires the real ones.
Selection and the threshold only ever see `val` data; test is evaluated for every model
but never used to choose (plan Global Constraints).
"""

import argparse
import json
import logging
import random
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from functools import partial
from importlib import metadata
from pathlib import Path
from typing import Protocol

import numpy as np
import numpy.typing as npt

from relayops.core.config import load_ml_settings
from relayops.core.git import current_commit
from relayops.core.logging import setup_logging
from relayops.data import banking77, clinc
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.ml import configure_environment
from relayops.ml.artifact import ModelMetadata, select_model_dir, write_metadata
from relayops.ml.calibration import (
    choose_threshold,
    fit_temperature,
    select_model,
    softmax,
    temperature_on_bound,
)
from relayops.ml.datasets import (
    SPLIT_SEED,
    Split,
    ood_sets,
    scenario_eval,
    split_train,
    test_without_train_duplicates,
)
from relayops.ml.finetune import FineTunedMiniLM
from relayops.ml.metrics import (
    classification_metrics,
    coverage,
    expected_calibration_error,
    latency_percentiles,
    ood_auroc,
    top_confusions,
    workflow_accuracy,
)
from relayops.ml.models import EmbeddingLogReg, LogitModel, TfidfLinearSVC, TfidfLogReg
from relayops.ml.report import (
    AuditRow,
    ComparisonResults,
    DataSummary,
    ErrorRow,
    ModelResult,
    RunInfo,
    ScenarioRow,
    ThresholdReport,
    write_reports,
)

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]
REPORTS_DIR = REPO_ROOT / "reports" / "phase3"
MINILM = "sentence-transformers/all-MiniLM-L6-v2"
MINILM_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
M4_NAME = FineTunedMiniLM.name
M4_SEEDS = (0, 1, 2)
# 15, not the planned 5: at 5 epochs the training loss was still falling (1.15), i.e. the
# model had not converged. Decided from training loss only (ruling 2026-11-22).
M4_EPOCHS = 15
QUICK_FIT_ROWS = 2000
QUICK_SAMPLE_SEED = 0
LATENCY_WARMUP = 10
LATENCY_CALLS = 200
LATENCY_THREADS = 4
ERROR_SAMPLE_SIZE = 30
ERROR_SAMPLE_SEED = SPLIT_SEED
AUDIT_SIZE = 20
SUMMARY_METRICS = (
    "val_macro_f1",
    "test_accuracy",
    "test_macro_f1",
    "test_weighted_f1",
    "test_dedup_macro_f1",
)
EVAL_SETS = ("calib", "val", "test", "test_dedup", "ood_tune", "ood_heldout", "scenarios")

FloatArray = npt.NDArray[np.float64]
Param = str | int | float | bool


@dataclass(frozen=True)
class ExperimentData:
    labels: list[str]
    fit: Split
    calib: Split
    val: Split
    test: Split
    test_dedup: Split
    ood_tune: list[str]
    ood_heldout: list[str]
    scenarios: list[tuple[str, str]]  # (text, expected workflow)
    revisions: dict[str, str]


@dataclass(frozen=True)
class ModelSpec:
    name: str
    seed: int
    params: dict[str, Param]
    build: Callable[[Callable[[int, float], None]], LogitModel]  # gets an epoch-loss logger
    gpu: bool = False  # trained on a GPU: report GPU latency too


class Tracker(Protocol):
    def parent_run(self, name: str) -> AbstractContextManager[str]: ...

    def child_run(self, name: str) -> AbstractContextManager[str]: ...

    def log_params(self, params: Mapping[str, Param]) -> None: ...

    def log_metrics(self, metrics: Mapping[str, float], step: int | None = None) -> None: ...

    def log_artifacts(self, directory: Path) -> None: ...


@dataclass(frozen=True)
class Outputs:
    reports_dir: Path
    models_dir: Path | None  # None: never save a model or move the pointer


@dataclass(frozen=True)
class Experiment:
    quick: bool
    data: ExperimentData
    specs: list[ModelSpec]
    workflows: Mapping[str, str]
    tracker: Tracker
    outputs: Outputs
    git_commit: str
    now: datetime
    library_versions: dict[str, str] = field(default_factory=dict)


@dataclass
class Evaluation:
    """One trained model: its plain-data result plus the arrays the report needs."""

    result: ModelResult
    model: LogitModel
    probs: dict[str, FloatArray]


def choose_outputs(
    quick: bool,
    models_dir: Path,
    make_temp_dir: Callable[[], Path],
    reports_dir: Path = REPORTS_DIR,
) -> Outputs:
    """Quick runs report to a temp folder and never touch models/ or reports/phase3."""
    if quick:
        return Outputs(reports_dir=make_temp_dir(), models_dir=None)
    return Outputs(reports_dir=reports_dir, models_dir=models_dir)


def _labels_array(split: Split) -> npt.NDArray[np.int64]:
    return np.asarray(split.labels, dtype=np.int64)


def measure_latency_ms(model: LogitModel, texts: Sequence[str]) -> dict[str, float]:
    """Single-text calls: 10 warm-ups (texts after the timed ones), then 200 timed calls."""
    timed = list(texts[:LATENCY_CALLS])
    warmup = list(texts[LATENCY_CALLS : LATENCY_CALLS + LATENCY_WARMUP]) or timed[:LATENCY_WARMUP]
    for text in warmup:
        model.logits([text])
    seconds: list[float] = []
    for text in timed:
        start = time.perf_counter()
        model.logits([text])
        seconds.append(time.perf_counter() - start)
    return latency_percentiles([s * 1000 for s in seconds])


@contextmanager
def _on_device(model: LogitModel, device: str) -> Iterator[None]:
    """Run a fine-tuned model on another device (for CPU latency), then put it back."""
    if not isinstance(model, FineTunedMiniLM):
        yield
        return
    previous = model.device
    model.device = device
    model._model.to(device)  # no public device switch on FineTunedMiniLM
    try:
        yield
    finally:
        model.device = previous
        model._model.to(previous)


def _latencies(
    model: LogitModel, spec: ModelSpec, val_texts: Sequence[str]
) -> tuple[dict[str, float], dict[str, float] | None]:
    """(cpu, gpu) latency; gpu is None unless the spec ran on a GPU."""
    gpu = measure_latency_ms(model, val_texts) if spec.gpu else None
    with _on_device(model, "cpu"):
        cpu = measure_latency_ms(model, val_texts)
    return cpu, gpu


def _calibrated_probs(
    model: LogitModel, data: ExperimentData
) -> tuple[dict[str, FloatArray], dict[str, FloatArray], float]:
    """Raw logits per set, calibrated probabilities per set, and T (fitted on calib only)."""
    inputs: dict[str, Sequence[str]] = {
        "calib": data.calib.texts,
        "val": data.val.texts,
        "test": data.test.texts,
        "test_dedup": data.test_dedup.texts,
        "ood_tune": data.ood_tune,
        "ood_heldout": data.ood_heldout,
        "scenarios": [text for text, _ in data.scenarios],
    }
    logits = {name: model.logits(texts) for name, texts in inputs.items()}
    temperature = fit_temperature(logits["calib"], _labels_array(data.calib))
    probs = {name: softmax(values, temperature) for name, values in logits.items()}
    return logits, probs, temperature


def _model_result(
    spec: ModelSpec,
    run_id: str,
    train_seconds: float,
    data: ExperimentData,
    logits: dict[str, FloatArray],
    probs: dict[str, FloatArray],
    temperature: float,
    latencies: tuple[dict[str, float], dict[str, float] | None],
) -> ModelResult:
    n_labels = len(data.labels)
    val = classification_metrics(_labels_array(data.val), probs["val"].argmax(axis=1), n_labels)
    test_y = _labels_array(data.test)
    test = classification_metrics(test_y, probs["test"].argmax(axis=1), n_labels)
    dedup = classification_metrics(
        _labels_array(data.test_dedup), probs["test_dedup"].argmax(axis=1), n_labels
    )
    cpu, gpu = latencies
    return ModelResult(
        name=spec.name,
        seed=spec.seed,
        mlflow_run_id=run_id,
        train_seconds=train_seconds,
        temperature=temperature,
        temperature_on_bound=temperature_on_bound(temperature),
        val_macro_f1=val["macro_f1"],
        test_accuracy=test["accuracy"],
        test_macro_f1=test["macro_f1"],
        test_weighted_f1=test["weighted_f1"],
        test_dedup_macro_f1=dedup["macro_f1"],
        ece_before=expected_calibration_error(softmax(logits["test"]), test_y),
        ece_after=expected_calibration_error(probs["test"], test_y),
        latency_cpu_p50_ms=cpu["p50"],
        latency_cpu_p95_ms=cpu["p95"],
        latency_gpu_p50_ms=None if gpu is None else gpu["p50"],
        latency_gpu_p95_ms=None if gpu is None else gpu["p95"],
    )


def evaluate_model(
    spec: ModelSpec,
    data: ExperimentData,
    run_id: str,
    on_epoch_end: Callable[[int, float], None],
) -> Evaluation:
    """Fit on `fit`, calibrate on `calib`, then score every other set."""
    model = spec.build(on_epoch_end)
    start = time.perf_counter()
    model.fit(data.fit.texts, data.fit.labels)
    train_seconds = time.perf_counter() - start
    logits, probs, temperature = _calibrated_probs(model, data)
    latencies = _latencies(model, spec, data.val.texts)
    result = _model_result(spec, run_id, train_seconds, data, logits, probs, temperature, latencies)
    return Evaluation(result, model, probs)


def _metrics_for_mlflow(result: ModelResult) -> dict[str, float]:
    return {
        key: float(value)
        for key, value in asdict(result).items()
        if isinstance(value, float) and not isinstance(value, bool)
    }


def _evaluate_spec(spec: ModelSpec, exp: Experiment) -> Evaluation:
    """One MLflow child run per model (and per M4 seed)."""
    name = f"{spec.name}-seed{spec.seed}"
    with exp.tracker.child_run(name) as run_id:
        exp.tracker.log_params({"model": spec.name, "seed": spec.seed, **spec.params})
        log.info("training %s", name)

        def log_epoch(epoch: int, loss: float) -> None:
            exp.tracker.log_metrics({"train_loss": loss}, step=epoch)

        evaluation = evaluate_model(spec, exp.data, run_id, log_epoch)
        exp.tracker.log_metrics(_metrics_for_mlflow(evaluation.result))
        log.info(
            "%s: val macro F1 %.4f, test macro F1 %.4f",
            name,
            evaluation.result.val_macro_f1,
            evaluation.result.test_macro_f1,
        )
    return evaluation


def best_per_model(evaluations: list[Evaluation]) -> list[Evaluation]:
    """One candidate per model name: its best seed on val (first seed wins ties)."""
    best: dict[str, Evaluation] = {}
    for evaluation in evaluations:
        current = best.get(evaluation.result.name)
        if current is None or evaluation.result.val_macro_f1 > current.result.val_macro_f1:
            best[evaluation.result.name] = evaluation
    return list(best.values())


def seed_summary(seeds: list[ModelResult]) -> dict[str, dict[str, float]]:
    """Mean and sample std (n-1; 0 for a single seed) of the headline metrics."""
    summary: dict[str, dict[str, float]] = {}
    for metric in SUMMARY_METRICS:
        values = np.array([getattr(m, metric) for m in seeds], dtype=float)
        std = float(values.std(ddof=1)) if len(values) > 1 else 0.0
        summary[metric] = {"mean": float(values.mean()), "std": std}
    return summary


def _threshold_report(selected: Evaluation) -> tuple[ThresholdReport, float | None]:
    """Threshold from val + OOD tune only; then measure test coverage and held-out rejection."""
    probs = selected.probs
    val_conf = probs["val"].max(axis=1)
    tune_conf = probs["ood_tune"].max(axis=1)
    choice = choose_threshold(val_conf, tune_conf)
    test_conf = probs["test"].max(axis=1)
    held_conf = probs["ood_heldout"].max(axis=1)
    threshold = choice.threshold
    report = ThresholdReport(
        threshold=threshold,
        note=choice.note,
        val_coverage=choice.val_coverage,
        test_coverage=None if threshold is None else coverage(test_conf, threshold),
        ood_rejection_tune=choice.ood_rejection_tune,
        ood_rejection_heldout=None if threshold is None else float(np.mean(held_conf < threshold)),
        auroc_tune=ood_auroc(val_conf, tune_conf),
        auroc_heldout=ood_auroc(test_conf, held_conf),
    )
    return report, threshold


def _scenario_rows(
    selected: Evaluation,
    data: ExperimentData,
    workflows: Mapping[str, str],
    threshold: float | None,
) -> list[ScenarioRow]:
    probs = selected.probs["scenarios"]
    rows: list[ScenarioRow] = []
    for (text, expected), prob in zip(data.scenarios, probs, strict=True):
        intent = data.labels[int(prob.argmax())]
        confidence = float(prob.max())
        rows.append(
            ScenarioRow(
                text=text,
                expected_workflow=expected,
                predicted_intent=intent,
                predicted_workflow=workflows[intent],
                confidence=confidence,
                uncertain=threshold is not None and confidence < threshold,
                correct=workflows[intent] == expected,
            )
        )
    return rows


def _error_sample(selected: Evaluation, data: ExperimentData) -> list[ErrorRow]:
    test_probs = selected.probs["test"]
    wrong = [
        i
        for i, (p, y) in enumerate(zip(test_probs.argmax(axis=1), data.test.labels, strict=True))
        if p != y
    ]
    chosen = sorted(
        random.Random(ERROR_SAMPLE_SEED).sample(wrong, min(ERROR_SAMPLE_SIZE, len(wrong)))
    )
    return [
        ErrorRow(
            text=data.test.texts[i],
            true_intent=data.labels[data.test.labels[i]],
            predicted_intent=data.labels[int(test_probs[i].argmax())],
            confidence=float(test_probs[i].max()),
        )
        for i in chosen
    ]


def _audit_rows(selected: Evaluation, data: ExperimentData) -> list[AuditRow]:
    conf = selected.probs["ood_tune"].max(axis=1)
    top = np.argsort(-conf, kind="stable")[:AUDIT_SIZE]
    return [AuditRow(text=data.ood_tune[int(i)], confidence=float(conf[i])) for i in top]


def _worst_recall(recalls: list[float], labels: list[str]) -> list[tuple[str, float]]:
    ranked = sorted(zip(labels, recalls, strict=True), key=lambda pair: (pair[1], pair[0]))
    return ranked[:10]


def _data_summary(exp: Experiment) -> DataSummary:
    d = exp.data
    return DataSummary(
        n_labels=len(d.labels),
        fit=len(d.fit.texts),
        calib=len(d.calib.texts),
        val=len(d.val.texts),
        test=len(d.test.texts),
        test_dedup=len(d.test_dedup.texts),
        ood_tune=len(d.ood_tune),
        ood_heldout=len(d.ood_heldout),
        scenarios=len(d.scenarios),
        split_seed=SPLIT_SEED,
        revisions=dict(d.revisions),
    )


def build_results(
    exp: Experiment, evaluations: list[Evaluation], run_id: str, wall_seconds: float
) -> tuple[ComparisonResults, Evaluation, float | None]:
    """Selection on val, threshold on val + OOD tune, then every report table."""
    candidates = best_per_model(evaluations)
    val_f1 = {c.result.name: c.result.val_macro_f1 for c in candidates}
    p95_cpu = {c.result.name: c.result.latency_cpu_p95_ms for c in candidates}
    selected_name = select_model(val_f1, p95_cpu)
    selected = next(c for c in candidates if c.result.name == selected_name)
    threshold_report, threshold = _threshold_report(selected)

    data = exp.data
    test_y = _labels_array(data.test)
    pred = selected.probs["test"].argmax(axis=1)
    recalls = classification_metrics(test_y, pred, len(data.labels))["per_class_recall"]
    m4_seeds = [e.result for e in evaluations if e.result.name == M4_NAME]
    results = ComparisonResults(
        quick=exp.quick,
        data=_data_summary(exp),
        models=[c.result for c in candidates],
        m4_seeds=m4_seeds,
        m4_summary=seed_summary(m4_seeds) if m4_seeds else {},
        selected=selected_name,
        selected_seed=selected.result.seed,
        threshold=threshold_report,
        workflow_accuracy=workflow_accuracy(test_y, pred, data.labels, exp.workflows),
        scenarios=_scenario_rows(selected, data, exp.workflows, threshold),
        confusions=top_confusions(test_y, pred, data.labels, 10),
        worst_recall=_worst_recall(recalls, data.labels),
        errors_sample=_error_sample(selected, data),
        audit=_audit_rows(selected, data),
        run=RunInfo(
            git_commit=exp.git_commit,
            created_at=exp.now.isoformat(),
            mlflow_run_id=run_id,
            wall_seconds=wall_seconds,
            library_versions=exp.library_versions,
        ),
    )
    return results, selected, threshold


def publish_model(
    models_dir: Path,
    selected: Evaluation,
    threshold: float | None,
    exp: Experiment,
    run_id: str,
) -> Path:
    """Save the model, then its metadata, then move the pointer: the pointer goes last."""
    task_dir = models_dir / "intent"
    model_dir = task_dir / run_id
    selected.model.save(model_dir)  # type: ignore[attr-defined]  # not part of LogitModel
    write_metadata(
        model_dir,
        ModelMetadata(
            model_kind=selected.result.name,
            labels=exp.data.labels,
            temperature=selected.result.temperature,
            threshold=threshold,
            seed=selected.result.seed,
            revisions=dict(exp.data.revisions),
            git_commit=exp.git_commit,
            mlflow_run_id=run_id,
            created_at=exp.now.isoformat(),
        ),
    )
    select_model_dir(task_dir, model_dir)
    return model_dir


def _parent_metrics(results: ComparisonResults) -> dict[str, float]:
    metrics = {
        "selected_val_macro_f1": next(
            m.val_macro_f1 for m in results.models if m.name == results.selected
        ),
        "workflow_accuracy": results.workflow_accuracy,
        "ood_auroc_heldout": results.threshold.auroc_heldout,
        "scenario_workflow_correct": float(sum(s.correct for s in results.scenarios)),
    }
    if results.threshold.threshold is not None:
        metrics["threshold"] = results.threshold.threshold
    if results.threshold.ood_rejection_heldout is not None:
        metrics["ood_rejection_heldout"] = results.threshold.ood_rejection_heldout
    return metrics


def execute(exp: Experiment) -> ComparisonResults:
    """Run the whole experiment against the given dependencies."""
    started = time.perf_counter()
    with exp.tracker.parent_run("intent-comparison") as run_id:
        exp.tracker.log_params({"quick": exp.quick, "git_commit": exp.git_commit})
        evaluations = [_evaluate_spec(spec, exp) for spec in exp.specs]
        results, selected, threshold = build_results(
            exp, evaluations, run_id, time.perf_counter() - started
        )
        exp.tracker.log_metrics(_parent_metrics(results))
        write_reports(results, exp.outputs.reports_dir)
        exp.tracker.log_artifacts(exp.outputs.reports_dir)
        if not exp.quick and exp.outputs.models_dir is not None:
            publish_model(exp.outputs.models_dir, selected, threshold, exp, run_id)
    return results


# ---- real wiring -----------------------------------------------------------------------


class MlflowTracker:
    """MLflow with a SQLite backend; experiments get an explicit file-URI artifact location."""

    def __init__(self, tracking_uri: str, artifact_dir: Path, experiment_name: str) -> None:
        import mlflow

        self._mlflow = mlflow
        mlflow.set_tracking_uri(tracking_uri)
        existing = mlflow.get_experiment_by_name(experiment_name)
        if existing is None:
            experiment_id = mlflow.create_experiment(
                experiment_name, artifact_location=artifact_dir.as_uri()
            )
        else:
            experiment_id = existing.experiment_id
        mlflow.set_experiment(experiment_id=experiment_id)

    @contextmanager
    def parent_run(self, name: str) -> Iterator[str]:
        with self._mlflow.start_run(run_name=name) as run:
            yield str(run.info.run_id)

    @contextmanager
    def child_run(self, name: str) -> Iterator[str]:
        with self._mlflow.start_run(run_name=name, nested=True) as run:
            yield str(run.info.run_id)

    def log_params(self, params: Mapping[str, Param]) -> None:
        self._mlflow.log_params(dict(params))

    def log_metrics(self, metrics: Mapping[str, float], step: int | None = None) -> None:
        self._mlflow.log_metrics(dict(metrics), step=step)

    def log_artifacts(self, directory: Path) -> None:
        self._mlflow.log_artifacts(str(directory))


def _library_versions() -> dict[str, str]:
    packages = ["scikit-learn", "numpy", "torch", "transformers", "sentence-transformers", "mlflow"]
    return {name: metadata.version(name) for name in packages}


def _load_data(data_dir: Path, quick: bool) -> ExperimentData:
    train_rows = banking77.load_split(data_dir / "banking77" / "train.parquet")
    test_rows = banking77.load_split(data_dir / "banking77" / "test.parquet")
    fit, calib, val = split_train([t for t, _ in train_rows], [y for _, y in train_rows])
    train_all = Split(tuple(t for t, _ in train_rows), tuple(y for _, y in train_rows))
    test = Split(tuple(t for t, _ in test_rows), tuple(y for _, y in test_rows))
    if quick:
        keep = sorted(
            random.Random(QUICK_SAMPLE_SEED).sample(range(len(fit.texts)), QUICK_FIT_ROWS)
        )
        fit = Split(tuple(fit.texts[i] for i in keep), tuple(fit.labels[i] for i in keep))
    tune, held = ood_sets(data_dir / "clinc")
    return ExperimentData(
        labels=banking77_labels(),
        fit=fit,
        calib=calib,
        val=val,
        test=test,
        test_dedup=test_without_train_duplicates(train_all, test),
        ood_tune=tune,
        ood_heldout=held,
        scenarios=scenario_eval(),
        revisions={
            "banking77": banking77.REVISION,
            "clinc": clinc.REVISION,
            "base_model": f"{MINILM}@{MINILM_REVISION}",
        },
    )


def banking77_labels() -> list[str]:
    labels: list[str] = json.loads(banking77.LABELS_FILE.read_text(encoding="utf-8"))
    return labels


def _build_m4(
    seed: int,
    epochs: int,
    n_labels: int,
    device: str,
    on_epoch_end: Callable[[int, float], None],
) -> LogitModel:
    return FineTunedMiniLM(
        MINILM,
        MINILM_REVISION,
        seed,
        n_labels,
        epochs=epochs,
        device=device,
        on_epoch_end=on_epoch_end,
    )


def training_device(cuda_available: bool, allow_cpu: bool) -> str:
    """CPU only when asked for: without a GPU, training otherwise refuses to start."""
    return "cpu" if allow_cpu and not cuda_available else "cuda"


def build_specs(quick: bool, n_labels: int, device: str) -> list[ModelSpec]:
    """M1-M4 with the fixed hyperparameters from the plan; quick = 1 epoch, 1 seed."""
    epochs = 1 if quick else M4_EPOCHS
    seeds = M4_SEEDS[:1] if quick else M4_SEEDS

    def spec(
        name: str,
        seed: int,
        build: Callable[[Callable[[int, float], None]], LogitModel],
        params: dict[str, Param],
        gpu: bool = False,
    ) -> ModelSpec:
        return ModelSpec(name, seed, params, build, gpu)

    specs = [
        spec(TfidfLogReg.name, 0, lambda _cb: TfidfLogReg(0, n_labels), {"C": 10}),
        spec(TfidfLinearSVC.name, 0, lambda _cb: TfidfLinearSVC(0, n_labels), {"C": 1.0}),
        spec(
            EmbeddingLogReg.name,
            0,
            lambda _cb: EmbeddingLogReg(MINILM, MINILM_REVISION, 0, "cpu", n_labels),
            {"C": 10, "encoder": MINILM, "revision": MINILM_REVISION, "device": "cpu"},
        ),
    ]
    m4_params: dict[str, Param] = {
        "epochs": epochs,
        "lr": 5e-5,
        "batch_size": 32,
        "max_length": 64,
        "revision": MINILM_REVISION,
        "device": device,
    }
    specs += [
        ModelSpec(
            M4_NAME,
            seed,
            m4_params,
            partial(_build_m4, seed, epochs, n_labels, device),
            gpu=device == "cuda",
        )
        for seed in seeds
    ]
    return specs


def run(quick: bool, allow_cpu: bool = False, reports_dir: Path = REPORTS_DIR) -> ComparisonResults:
    """The real experiment: real data, real models, MLflow under ~/.relayops."""
    import torch

    configure_environment()
    settings = load_ml_settings()
    torch.set_num_threads(LATENCY_THREADS)
    data = _load_data(settings.data_dir, quick)
    exp = Experiment(
        quick=quick,
        data=data,
        specs=build_specs(
            quick, len(data.labels), training_device(torch.cuda.is_available(), allow_cpu)
        ),
        workflows=INTENT_WORKFLOWS,
        tracker=MlflowTracker(
            settings.mlflow_tracking_uri,
            settings.mlflow_artifacts_dir,
            "intent-quick" if quick else "intent",
        ),
        outputs=choose_outputs(
            quick,
            settings.models_dir,
            lambda: Path(tempfile.mkdtemp(prefix="relayops-intent-")),
            reports_dir,
        ),
        git_commit=current_commit(REPO_ROOT),
        now=datetime.now(UTC),
        library_versions=_library_versions(),
    )
    return execute(exp)


def main() -> None:
    parser = argparse.ArgumentParser(description="Train and compare the intent classifiers.")
    parser.add_argument("--quick", action="store_true", help="1 epoch, 1 seed, 2,000 fit rows")
    parser.add_argument("--allow-cpu", action="store_true", help="fine-tune without a GPU")
    parser.add_argument(
        "--report-dir", type=Path, default=REPORTS_DIR, help="write the report here"
    )
    args = parser.parse_args()
    setup_logging("INFO")
    results = run(args.quick, args.allow_cpu, args.report_dir)
    selected = next(m for m in results.models if m.name == results.selected)
    print(f"selected: {results.selected} (seed {results.selected_seed})")
    print(f"val macro F1 {selected.val_macro_f1:.4f}, test macro F1 {selected.test_macro_f1:.4f}")
    print(f"MLflow run: {results.run.mlflow_run_id}; wall {results.run.wall_seconds:.0f} s")


if __name__ == "__main__":
    main()

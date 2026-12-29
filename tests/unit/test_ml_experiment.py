import json
import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from relayops.ml import artifact, calibration, experiment
from relayops.ml.calibration import softmax
from relayops.ml.datasets import Split
from relayops.ml.experiment import (
    M4_NAME,
    Experiment,
    ExperimentData,
    ModelSpec,
    Outputs,
    build_specs,
    choose_outputs,
    execute,
    training_device,
)

LABELS = ["l0", "l1", "l2"]
WORKFLOWS = {"l0": "wf_a", "l1": "wf_a", "l2": "wf_b"}
NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)


class FakeModel:
    """Predicts label k for texts 'k<n> item <i>'; every `wrong_every`-th item is shifted."""

    def __init__(self, name: str, wrong_every: int = 0, save_log: list[str] | None = None) -> None:
        self.name = name
        self.wrong_every = wrong_every
        self.save_log = save_log
        self.fitted_on = 0

    def fit(self, texts: Sequence[str], labels: Sequence[int]) -> None:
        self.fitted_on = len(texts)

    def logits(self, texts: Sequence[str]) -> npt.NDArray[np.float64]:
        out = np.zeros((len(texts), 3))
        for row, text in enumerate(texts):
            if not text.startswith("k"):
                continue  # unknown text: uniform logits
            label = int(text[1])
            item = int(text.split()[-1])
            if self.wrong_every and item % self.wrong_every == 0:
                label = (label + 1) % 3
            out[row, label] = 4.0
        return out

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True)
        (directory / "weights.bin").write_text("x")
        if self.save_log is not None:
            self.save_log.append("save")


def _split(count: int, offset: int = 0) -> Split:
    texts = [f"k{i % 3} item {i + offset}" for i in range(count)]
    return Split(tuple(texts), tuple(i % 3 for i in range(count)))


def make_data() -> ExperimentData:
    test = Split(
        _split(30, 100).texts + ("unknown words one", "unknown words two"),
        _split(30, 100).labels + (0, 1),
    )
    return ExperimentData(
        labels=LABELS,
        fit=_split(30, 0),
        calib=_split(30, 30),
        val=_split(30, 60),
        test=test,
        test_dedup=Split(test.texts[:-1], test.labels[:-1]),
        ood_tune=[f"zzz tune {i}" for i in range(12)],
        ood_heldout=[f"zzz held {i}" for i in range(8)],
        scenarios=[(f"k{i % 3} item {200 + i}", "wf_a") for i in range(10)],
        revisions={"banking77": "rev-b", "base_model": "rev-m"},
    )


class FakeTracker:
    def __init__(self) -> None:
        self.events: list[str] = []

    @contextmanager
    def parent_run(self, name: str) -> Iterator[str]:
        self.events.append("parent")
        yield "run-1"

    @contextmanager
    def child_run(self, name: str) -> Iterator[str]:
        self.events.append(f"child:{name}")
        yield f"child-{len(self.events)}"

    def log_params(self, params: Mapping[str, Any]) -> None: ...

    def log_metrics(self, metrics: Mapping[str, float], step: int | None = None) -> None: ...

    def log_artifacts(self, directory: Path) -> None:
        self.events.append("artifacts")


def _spec(
    name: str, seed: int = 0, wrong_every: int = 0, log: list[str] | None = None
) -> ModelSpec:
    def build(on_epoch_end: Callable[[int, float], None]) -> FakeModel:
        return FakeModel(name, wrong_every, log)

    return ModelSpec(name=name, seed=seed, params={"seed": seed}, build=build)


def make_experiment(tmp_path: Path, specs: list[ModelSpec], quick: bool = False) -> Experiment:
    return Experiment(
        quick=quick,
        data=make_data(),
        specs=specs,
        workflows=WORKFLOWS,
        tracker=FakeTracker(),
        outputs=Outputs(reports_dir=tmp_path / "reports", models_dir=tmp_path / "models"),
        git_commit="deadbeef",
        now=NOW,
    )


def test_runner_passes_only_val_to_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def spy_select(val_f1: dict[str, float], p95: dict[str, float]) -> str:
        seen["select"] = (dict(val_f1), dict(p95))
        return real_select(val_f1, p95)

    def spy_threshold(val_conf: Any, ood_conf: Any) -> Any:
        seen["threshold"] = (np.array(val_conf), np.array(ood_conf))
        return real_threshold(val_conf, ood_conf)

    real_select, real_threshold = calibration.select_model, calibration.choose_threshold
    monkeypatch.setattr("relayops.ml.experiment.select_model", spy_select)
    monkeypatch.setattr("relayops.ml.experiment.choose_threshold", spy_threshold)
    exp = make_experiment(tmp_path, [_spec("good"), _spec("flawed", wrong_every=2)])

    results = execute(exp)

    by_name = {m.name: m for m in results.models}
    assert seen["select"][0] == {n: m.val_macro_f1 for n, m in by_name.items()}
    selected = FakeModel(results.selected)  # the perfect-prediction model
    temperature = by_name[results.selected].temperature
    val_conf, ood_conf = seen["threshold"]
    expected_val = softmax(selected.logits(exp.data.val.texts), temperature).max(axis=1)
    expected_ood = softmax(selected.logits(exp.data.ood_tune), temperature).max(axis=1)
    test_conf = softmax(selected.logits(exp.data.test.texts), temperature).max(axis=1)
    assert np.array_equal(val_conf, expected_val)
    assert np.array_equal(ood_conf, expected_ood)
    assert len(val_conf) != len(test_conf)


def test_temperature_is_fit_on_calib_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, Any]] = []
    real = calibration.fit_temperature

    def spy(logits: Any, labels: Any) -> float:
        calls.append((np.array(logits), np.array(labels)))
        return real(logits, labels)

    monkeypatch.setattr("relayops.ml.experiment.fit_temperature", spy)
    exp = make_experiment(tmp_path, [_spec("good")])

    execute(exp)

    logits, labels = calls[0]
    assert labels.tolist() == list(exp.data.calib.labels)
    assert np.array_equal(logits, FakeModel("good").logits(exp.data.calib.texts))


def test_selection_prefers_the_better_model_and_trains_on_fit_only(tmp_path: Path) -> None:
    exp = make_experiment(tmp_path, [_spec("flawed", wrong_every=2), _spec("good")])

    results = execute(exp)

    assert results.selected == "good"
    assert [m.name for m in results.models] == ["flawed", "good"]
    assert results.data.fit == 30 and results.data.test_dedup == 31


def test_m4_best_seed_is_candidate_and_seeds_are_summarised(tmp_path: Path) -> None:
    m4 = "finetuned_minilm"
    specs = [
        _spec(m4, seed=0, wrong_every=2),
        _spec(m4, seed=1),
        _spec(m4, seed=2, wrong_every=3),
    ]
    exp = make_experiment(tmp_path, specs)

    results = execute(exp)

    assert [m.seed for m in results.m4_seeds] == [0, 1, 2]
    assert [m.seed for m in results.models if m.name == m4] == [1]
    assert results.selected_seed == 1
    assert set(results.m4_summary["test_macro_f1"]) == {"mean", "std"}
    assert results.m4_summary["val_macro_f1"]["std"] > 0


def test_scenarios_report_predictions_and_workflow_match(tmp_path: Path) -> None:
    results = execute(make_experiment(tmp_path, [_spec("good")]))

    assert len(results.scenarios) == 10
    first = results.scenarios[0]
    assert first.predicted_intent == "l0" and first.predicted_workflow == "wf_a"
    assert first.correct is True
    assert results.scenarios[2].correct is False  # l2 maps to wf_b, expected wf_a


def test_metadata_contains_required_keys(tmp_path: Path) -> None:
    exp = make_experiment(tmp_path, [_spec("good")])

    results = execute(exp)

    model_dir = artifact.selected_model_dir(tmp_path / "models" / "intent")
    metadata = json.loads((model_dir / "metadata.json").read_text())
    assert set(metadata) == {
        "model_kind",
        "labels",
        "temperature",
        "threshold",
        "seed",
        "revisions",
        "git_commit",
        "mlflow_run_id",
        "created_at",
    }
    assert model_dir.name == "run-1" == metadata["mlflow_run_id"]
    assert metadata["labels"] == LABELS
    assert metadata["git_commit"] == "deadbeef"
    assert metadata["created_at"] == NOW.isoformat()
    assert metadata["temperature"] == results.models[0].temperature
    assert metadata["revisions"] == exp.data.revisions


def test_selected_pointer_written_last_and_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    replaced: list[str] = []
    real_meta, real_select_dir, real_replace = (
        artifact.write_metadata,
        artifact.select_model_dir,
        os.replace,
    )

    def spy_meta(model_dir: Path, metadata: Any) -> None:
        calls.append("write_metadata")
        real_meta(model_dir, metadata)

    def spy_select_dir(task_dir: Path, model_dir: Path) -> None:
        calls.append("select_model_dir")
        assert not (task_dir / "selected.json").exists()
        real_select_dir(task_dir, model_dir)

    def spy_replace(src: Any, dst: Any) -> None:
        replaced.append(Path(dst).name)
        real_replace(src, dst)

    monkeypatch.setattr("relayops.ml.experiment.write_metadata", spy_meta)
    monkeypatch.setattr("relayops.ml.experiment.select_model_dir", spy_select_dir)
    monkeypatch.setattr("relayops.ml.artifact.os.replace", spy_replace)
    exp = make_experiment(tmp_path, [_spec("good", log=calls)])

    execute(exp)

    assert calls == ["save", "write_metadata", "select_model_dir"]
    assert replaced[-1] == "selected.json"
    assert not list((tmp_path / "models" / "intent").glob("*.tmp"))


def test_quick_mode_never_writes_models_or_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        "relayops.ml.experiment.write_metadata", lambda *a: calls.append("metadata")
    )
    monkeypatch.setattr(
        "relayops.ml.experiment.select_model_dir", lambda *a: calls.append("pointer")
    )
    exp = make_experiment(tmp_path, [_spec("good", log=calls)], quick=True)

    execute(exp)

    assert calls == []
    assert not (tmp_path / "models").exists()
    assert (tmp_path / "reports" / "intent_comparison.md").exists()  # temp report dir only


def test_choose_outputs_quick_uses_temp_dir_and_no_models(tmp_path: Path) -> None:
    outputs = choose_outputs(
        quick=True, models_dir=tmp_path / "models", make_temp_dir=lambda: tmp_path / "tmp"
    )

    assert outputs.models_dir is None
    assert outputs.reports_dir == tmp_path / "tmp"
    assert outputs.reports_dir != experiment.REPORTS_DIR


def test_choose_outputs_full_writes_phase3_reports(tmp_path: Path) -> None:
    outputs = choose_outputs(quick=False, models_dir=tmp_path / "models", make_temp_dir=Path)

    assert outputs.reports_dir == experiment.REPORTS_DIR
    assert outputs.models_dir == tmp_path / "models"


def test_cpu_training_is_opt_in_and_claims_no_gpu_latency() -> None:
    cpu = [s for s in build_specs(quick=True, n_labels=2, device="cpu") if s.name == M4_NAME]
    cuda = [s for s in build_specs(quick=True, n_labels=2, device="cuda") if s.name == M4_NAME]

    assert [(s.gpu, s.params["device"]) for s in cpu] == [(False, "cpu")]
    assert [(s.gpu, s.params["device"]) for s in cuda] == [(True, "cuda")]


@pytest.mark.parametrize(
    ("cuda_available", "allow_cpu", "device"),
    [(True, False, "cuda"), (True, True, "cuda"), (False, True, "cpu"), (False, False, "cuda")],
)
def test_training_device(cuda_available: bool, allow_cpu: bool, device: str) -> None:
    # Without a GPU or --allow-cpu it stays "cuda", so training refuses with a clear error.
    assert training_device(cuda_available, allow_cpu) == device

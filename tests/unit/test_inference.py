from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from relayops.core.config import MLSettings
from relayops.ml import inference
from relayops.ml.artifact import ArtifactError, ModelMetadata, write_metadata
from relayops.ml.inference import IntentClassifier, Prediction, load_intent_classifier

LABELS = ["failed_transfer", "card_arrival", "age_limit", "Refund_not_showing_up"]


class FakeModel:
    name = "fake_kind"

    def __init__(self, row: Sequence[float]) -> None:
        self.row = np.asarray(row, dtype=np.float64)

    def fit(self, texts: Sequence[str], labels: Sequence[int]) -> None:
        raise NotImplementedError

    def logits(self, texts: Sequence[str]) -> np.ndarray:
        return np.tile(self.row, (len(texts), 1))


def _meta(threshold: float | None, kind: str = "fake_kind") -> ModelMetadata:
    return ModelMetadata(
        model_kind=kind,
        labels=LABELS,
        temperature=1.0,
        threshold=threshold,
        seed=1,
        revisions={},
        git_commit="x",
        mlflow_run_id="r",
        created_at="2026-11-22T00:00:00+00:00",
    )


def test_prediction_returns_top3_and_workflow() -> None:
    clf = IntentClassifier(FakeModel([5.0, 3.0, 1.0, 0.0]), _meta(0.5))

    pred = clf.predict("hi")

    assert pred.intent == "failed_transfer"
    assert pred.workflow == "failed_transfer"
    assert [name for name, _ in pred.top3] == ["failed_transfer", "card_arrival", "age_limit"]
    assert pred.confidence == pred.top3[0][1]
    assert not pred.uncertain


def test_prediction_marks_uncertain_below_threshold() -> None:
    clf = IntentClassifier(FakeModel([0.1, 0.0, 0.0, 0.0]), _meta(0.9))

    assert clf.predict("hi").uncertain


def test_no_threshold_means_never_uncertain() -> None:
    clf = IntentClassifier(FakeModel([0.0, 0.0, 0.0, 0.0]), _meta(None))

    assert not clf.predict("hi").uncertain
    assert not clf.has_threshold


def test_load_refuses_incomplete_artifact(tmp_path: Path) -> None:
    with pytest.raises(ArtifactError):
        IntentClassifier.load(tmp_path)


def test_unknown_model_kind_raises(tmp_path: Path) -> None:
    write_metadata(tmp_path, _meta(0.5, kind="mystery"))

    with pytest.raises(ArtifactError, match="mystery"):
        IntentClassifier.load(tmp_path)


def test_load_uses_registry_loader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_metadata(tmp_path, _meta(0.5))
    monkeypatch.setitem(inference.LOADERS, "fake_kind", lambda _d: FakeModel([1, 0, 0, 0]))

    assert isinstance(IntentClassifier.load(tmp_path).predict("x"), Prediction)


def test_build_app_follows_selected_pointer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from relayops.ml.artifact import select_model_dir

    task_dir = tmp_path / "intent"
    model_dir = task_dir / "m1"
    model_dir.mkdir(parents=True)
    write_metadata(model_dir, _meta(0.5))
    select_model_dir(task_dir, model_dir)
    seen: list[Path] = []

    def loader(d: Path) -> FakeModel:
        seen.append(d)
        return FakeModel([1, 0, 0, 0])

    monkeypatch.setitem(inference.LOADERS, "fake_kind", loader)

    clf = load_intent_classifier(MLSettings(models_dir=tmp_path, _env_file=None))

    assert clf is not None
    assert seen == [model_dir]


def test_load_intent_classifier_none_when_no_model(tmp_path: Path) -> None:
    assert load_intent_classifier(MLSettings(models_dir=tmp_path, _env_file=None)) is None


def _write(tmp_path: Path, labels: list[str]) -> Path:
    meta = _meta(0.5)
    write_metadata(tmp_path, ModelMetadata(**{**meta.__dict__, "labels": labels}))
    return tmp_path


def test_load_refuses_labels_outside_the_intent_mapping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(inference.LOADERS, "fake_kind", lambda _d: FakeModel([1, 0, 0, 0]))

    with pytest.raises(ArtifactError, match="unknown intent labels"):
        IntentClassifier.load(_write(tmp_path, [*LABELS[:3], "bogus_label"]))


def test_load_refuses_logit_width_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(inference.LOADERS, "fake_kind", lambda _d: FakeModel([1, 0, 0]))

    with pytest.raises(ArtifactError, match="outputs 3 scores"):
        IntentClassifier.load(_write(tmp_path, LABELS))


def test_unreadable_model_files_leave_api_without_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_d: Path) -> FakeModel:
        raise OSError("weights missing")

    monkeypatch.setitem(inference.LOADERS, "fake_kind", broken)
    settings = MLSettings(intent_model_dir=_write(tmp_path, LABELS))

    assert load_intent_classifier(settings) is None

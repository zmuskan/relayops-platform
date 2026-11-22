from pathlib import Path

import pytest

from relayops.ml.artifact import (
    ArtifactError,
    ModelMetadata,
    read_metadata,
    select_model_dir,
    selected_model_dir,
    write_metadata,
)


def metadata() -> ModelMetadata:
    return ModelMetadata(
        model_kind="tfidf_logreg",
        labels=["a", "b"],
        temperature=1.5,
        threshold=0.4,
        seed=0,
        revisions={"banking77": "rev"},
        git_commit="abc",
        mlflow_run_id="run1",
        created_at="2026-11-22T00:00:00+00:00",
    )


def test_metadata_round_trip(tmp_path: Path) -> None:
    write_metadata(tmp_path, metadata())

    assert read_metadata(tmp_path) == metadata()


def test_directory_without_metadata_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ArtifactError, match="incomplete"):
        read_metadata(tmp_path)


def test_metadata_with_wrong_keys_is_refused(tmp_path: Path) -> None:
    (tmp_path / "metadata.json").write_text('{"model_kind": "x"}', encoding="utf-8")

    with pytest.raises(ArtifactError):
        read_metadata(tmp_path)


def test_selected_pointer_round_trip(tmp_path: Path) -> None:
    model_dir = tmp_path / "run1"
    model_dir.mkdir()
    write_metadata(model_dir, metadata())

    select_model_dir(tmp_path, model_dir)

    assert selected_model_dir(tmp_path) == model_dir
    assert not list(tmp_path.glob("*.tmp"))


def test_cannot_select_incomplete_model(tmp_path: Path) -> None:
    model_dir = tmp_path / "run1"
    model_dir.mkdir()

    with pytest.raises(ArtifactError):
        select_model_dir(tmp_path, model_dir)
    assert not (tmp_path / "selected.json").exists()


def test_missing_pointer_raises(tmp_path: Path) -> None:
    with pytest.raises(ArtifactError, match="selected.json"):
        selected_model_dir(tmp_path)

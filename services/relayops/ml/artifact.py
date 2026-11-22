"""The on-disk contract between training and serving a model.

A model directory holds the model's own files plus `metadata.json` (written last, so a
crashed save leaves no metadata and is refused). `<models_dir>/<task>/selected.json`
names the one directory the API serves; it is replaced atomically, so a reader never
sees a half-written pointer. Quick/smoke runs never call these writers.
"""

import json
import math
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

METADATA_FILE = "metadata.json"
SELECTED_FILE = "selected.json"
# Model directories are named after MLflow run ids: one plain path segment, no separators.
_PLAIN_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


class ArtifactError(Exception):
    """A model directory or pointer is missing or incomplete."""


@dataclass(frozen=True)
class ModelMetadata:
    model_kind: str  # LogitModel.name, e.g. "tfidf_logreg" or "finetuned_minilm"
    labels: list[str]  # label names in logit-column order
    temperature: float
    threshold: float | None  # None: no useful OOD threshold was found
    seed: int
    revisions: dict[str, str]  # e.g. {"base_model": "...", "banking77": "..."}
    git_commit: str
    mlflow_run_id: str
    created_at: str  # ISO 8601 UTC


def _write_json_atomically(path: Path, data: object) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)  # atomic on Windows and POSIX within one volume


def write_metadata(model_dir: Path, metadata: ModelMetadata) -> None:
    """Call after the model files are saved: metadata is the 'complete' marker."""
    _write_json_atomically(model_dir / METADATA_FILE, asdict(metadata))


def read_metadata(model_dir: Path) -> ModelMetadata:
    path = model_dir / METADATA_FILE
    if not path.is_file():
        raise ArtifactError(f"{model_dir} has no {METADATA_FILE}: incomplete or not a model")
    raw = json.loads(path.read_text(encoding="utf-8"))
    try:
        metadata = ModelMetadata(**raw)
    except TypeError as exc:
        raise ArtifactError(f"{path} does not match ModelMetadata: {exc}") from exc
    _validate(metadata, path)
    return metadata


def _validate(metadata: ModelMetadata, path: Path) -> None:
    """Reject values that would make predictions silently wrong."""
    t = metadata.temperature
    if not (isinstance(t, int | float) and math.isfinite(t) and t > 0):
        raise ArtifactError(f"{path}: temperature must be a positive finite number, got {t!r}")
    th = metadata.threshold
    if th is not None and not (isinstance(th, int | float) and 0.0 <= th <= 1.0):
        raise ArtifactError(f"{path}: threshold must be null or within [0, 1], got {th!r}")
    labels = metadata.labels
    if not labels or len(set(labels)) != len(labels):
        raise ArtifactError(f"{path}: labels must be a non-empty list of unique names")


def select_model_dir(task_dir: Path, model_dir: Path) -> None:
    """Point the API at `model_dir` (must already have metadata). Written last."""
    read_metadata(model_dir)
    task_dir.mkdir(parents=True, exist_ok=True)
    _write_json_atomically(task_dir / SELECTED_FILE, {"model_dir": model_dir.name})


def selected_model_dir(task_dir: Path) -> Path:
    """The directory named by the pointer; raises ArtifactError if absent or incomplete."""
    pointer = task_dir / SELECTED_FILE
    if not pointer.is_file():
        raise ArtifactError(f"no {SELECTED_FILE} in {task_dir}")
    name = str(json.loads(pointer.read_text(encoding="utf-8"))["model_dir"])
    if not _PLAIN_NAME.match(name):
        raise ArtifactError(f"{pointer}: model_dir must be a plain directory name, got {name!r}")
    model_dir: Path = task_dir / name
    read_metadata(model_dir)
    return model_dir

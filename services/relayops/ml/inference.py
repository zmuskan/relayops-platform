"""Serve one selected intent model: logits -> calibrated confidence -> uncertainty flag."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from relayops.core.config import MLSettings
from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.ml.artifact import ArtifactError, ModelMetadata, read_metadata, selected_model_dir
from relayops.ml.calibration import softmax
from relayops.ml.models import EmbeddingLogReg, LogitModel, TfidfLinearSVC, TfidfLogReg

logger = logging.getLogger(__name__)

TOP_K = 3


@dataclass(frozen=True)
class Prediction:
    intent: str
    workflow: str
    confidence: float
    top3: list[tuple[str, float]]
    uncertain: bool


def _load_finetuned(model_dir: Path) -> LogitModel:
    # Imported lazily: it pulls in torch/transformers, which the other kinds never need.
    from relayops.ml.finetune import FineTunedMiniLM

    return FineTunedMiniLM.load(model_dir)


LOADERS: dict[str, Callable[[Path], LogitModel]] = {
    TfidfLogReg.name: TfidfLogReg.load,
    TfidfLinearSVC.name: TfidfLinearSVC.load,
    EmbeddingLogReg.name: EmbeddingLogReg.load,
    "finetuned_minilm": _load_finetuned,
}


class IntentClassifier:
    def __init__(self, model: LogitModel, metadata: ModelMetadata) -> None:
        self.model = model
        self.metadata = metadata

    @property
    def has_threshold(self) -> bool:
        """False means training found no useful OOD threshold, so nothing is ever uncertain."""
        return self.metadata.threshold is not None

    @classmethod
    def load(cls, model_dir: Path) -> "IntentClassifier":
        metadata = read_metadata(model_dir)  # refuses a directory without metadata.json
        loader = LOADERS.get(metadata.model_kind)
        if loader is None:
            raise ArtifactError(f"unknown model_kind {metadata.model_kind!r} in {model_dir}")
        unknown = sorted(set(metadata.labels) - set(INTENT_WORKFLOWS))
        if unknown:
            raise ArtifactError(f"{model_dir}: unknown intent labels {unknown[:5]}")
        model = loader(model_dir)
        width = model.logits(["health check"]).shape[1]  # fail at load, not at first request
        if width != len(metadata.labels):
            raise ArtifactError(
                f"{model_dir}: model outputs {width} scores but metadata lists "
                f"{len(metadata.labels)} labels"
            )
        return cls(model, metadata)

    def predict(self, text: str) -> Prediction:
        logits = self.model.logits([text])
        probs = softmax(logits, self.metadata.temperature)[0]
        order = np.argsort(-probs)[:TOP_K]
        labels = self.metadata.labels
        top3 = [(labels[i], float(probs[i])) for i in order]
        intent, confidence = top3[0]
        threshold = self.metadata.threshold
        uncertain = threshold is not None and confidence < threshold
        return Prediction(intent, INTENT_WORKFLOWS[intent], confidence, top3, uncertain)


def load_intent_classifier(settings: MLSettings) -> IntentClassifier | None:
    """Load the configured or selected model; None (with a warning) if none is usable."""
    try:
        model_dir = settings.intent_model_dir or selected_model_dir(settings.models_dir / "intent")
        return IntentClassifier.load(model_dir)
    except (ArtifactError, OSError, ValueError) as exc:
        # The API must still start (model "not_loaded") when files are missing or corrupt.
        logger.warning("intent model not loaded: %s", exc)
        return None

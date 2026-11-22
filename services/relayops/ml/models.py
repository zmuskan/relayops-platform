"""Baseline intent models M1-M3 (plan Global Constraints: fixed hyperparameters, no search).

Every model exposes raw logits with one column per label index, so calibration and
evaluation treat them identically. Heavy libraries (sentence-transformers, torch) are
imported only inside `EmbeddingLogReg`, keeping `import relayops.ml.models` cheap.
"""

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol, Self

import joblib
import numpy as np
import numpy.typing as npt
from sklearn.base import ClassifierMixin
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

FloatArray = npt.NDArray[np.float64]
Encoder = Callable[[Sequence[str]], FloatArray]

MISSING_LABEL_LOGIT = -1e9  # labels absent from training must never win an argmax
META_FILE = "model.json"
CLASSIFIER_FILE = "classifier.joblib"
ENCODER_DIR = "encoder"


class LogitModel(Protocol):
    name: str

    def fit(self, texts: Sequence[str], labels: Sequence[int]) -> None: ...

    def logits(self, texts: Sequence[str]) -> FloatArray: ...


def _expand_logits(
    scores: npt.NDArray[np.floating[Any]], classes: npt.NDArray[np.integer[Any]], n_labels: int
) -> FloatArray:
    """Place sklearn's per-class scores into label-index columns 0..n_labels-1."""
    scores = np.asarray(scores, dtype=np.float64)
    if scores.ndim == 1:  # binary case: sklearn returns one score for classes_[1]
        scores = np.stack([-scores / 2, scores / 2], axis=1)
    out = np.full((scores.shape[0], n_labels), MISSING_LABEL_LOGIT, dtype=np.float64)
    out[:, classes] = scores
    return out


def _write_meta(directory: Path, meta: dict[str, Any]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")


def _read_meta(directory: Path, kind: str) -> dict[str, Any]:
    meta: dict[str, Any] = json.loads((directory / META_FILE).read_text(encoding="utf-8"))
    if meta.get("kind") != kind:
        raise ValueError(f"expected kind {kind!r}, found {meta.get('kind')!r} in {directory}")
    return meta


def _tfidf_features() -> FeatureUnion:
    return FeatureUnion(
        [
            ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True)),
            (
                "char",
                TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True),
            ),
        ]
    )


class _TfidfModel:
    """Shared TF-IDF pipeline; subclasses only choose the classifier."""

    name: str

    def __init__(self, seed: int, n_labels: int) -> None:
        self.seed = seed
        self.n_labels = n_labels
        self.pipeline = Pipeline([("features", _tfidf_features()), ("clf", self._classifier())])

    def _classifier(self) -> ClassifierMixin:
        raise NotImplementedError

    def fit(self, texts: Sequence[str], labels: Sequence[int]) -> None:
        self.pipeline.fit(list(texts), list(labels))

    def logits(self, texts: Sequence[str]) -> FloatArray:
        scores = self.pipeline.decision_function(list(texts))
        return _expand_logits(scores, self.pipeline.classes_, self.n_labels)

    def save(self, directory: Path) -> None:
        _write_meta(directory, {"kind": self.name, "seed": self.seed, "n_labels": self.n_labels})
        joblib.dump(self.pipeline, directory / CLASSIFIER_FILE)

    @classmethod
    def load(cls, directory: Path) -> Self:
        meta = _read_meta(directory, cls.name)
        model = cls(seed=meta["seed"], n_labels=meta["n_labels"])
        model.pipeline = joblib.load(directory / CLASSIFIER_FILE)
        return model


class TfidfLogReg(_TfidfModel):
    name = "tfidf_logreg"

    def _classifier(self) -> ClassifierMixin:
        return LogisticRegression(C=10, max_iter=2000, random_state=self.seed)


class TfidfLinearSVC(_TfidfModel):
    name = "tfidf_linearsvc"

    def _classifier(self) -> ClassifierMixin:
        return LinearSVC(C=1.0, max_iter=5000, random_state=self.seed)


class EmbeddingLogReg:
    """Frozen sentence embeddings + logistic regression."""

    name = "embedding_logreg"

    def __init__(
        self,
        model_name: str,
        revision: str,
        seed: int,
        device: str,
        n_labels: int,
        encoder: Encoder | None = None,
    ) -> None:
        self.model_name = model_name
        self.revision = revision
        self.seed = seed
        self.device = device
        self.n_labels = n_labels
        self._injected = encoder is not None
        self._encoder = encoder
        self._st_model: Any = None
        self._cache: dict[tuple[str, ...], FloatArray] = {}
        self.classifier = LogisticRegression(C=10, max_iter=2000, random_state=seed)

    def _load_encoder(self, source: str, revision: str | None, local_only: bool) -> Encoder:
        from relayops.ml import configure_environment

        configure_environment()
        from sentence_transformers import SentenceTransformer

        self._st_model = SentenceTransformer(
            source, revision=revision, device=self.device, local_files_only=local_only
        )

        def encode(texts: Sequence[str]) -> FloatArray:
            vectors = self._st_model.encode(
                list(texts), normalize_embeddings=True, convert_to_numpy=True
            )
            return np.asarray(vectors, dtype=np.float64)

        return encode

    def _embed(self, texts: Sequence[str]) -> FloatArray:
        key = tuple(texts)
        if key not in self._cache:
            if self._encoder is None:
                self._encoder = self._load_encoder(self.model_name, self.revision, False)
            self._cache[key] = np.asarray(self._encoder(texts), dtype=np.float64)
        return self._cache[key]

    def fit(self, texts: Sequence[str], labels: Sequence[int]) -> None:
        self.classifier.fit(self._embed(texts), list(labels))

    def logits(self, texts: Sequence[str]) -> FloatArray:
        scores = self.classifier.decision_function(self._embed(texts))
        return _expand_logits(scores, self.classifier.classes_, self.n_labels)

    def save(self, directory: Path) -> None:
        """Save the classifier and, for a real encoder, the encoder itself (self-contained)."""
        _write_meta(
            directory,
            {
                "kind": self.name,
                "seed": self.seed,
                "n_labels": self.n_labels,
                "model_name": self.model_name,
                "revision": self.revision,
                "device": self.device,
            },
        )
        joblib.dump(self.classifier, directory / CLASSIFIER_FILE)
        if not self._injected:
            if self._st_model is None:
                self._encoder = self._load_encoder(self.model_name, self.revision, False)
            self._st_model.save(str(directory / ENCODER_DIR))

    @classmethod
    def load(cls, directory: Path, encoder: Encoder | None = None) -> Self:
        meta = _read_meta(directory, cls.name)
        model = cls(
            meta["model_name"],
            meta["revision"],
            meta["seed"],
            meta["device"],
            meta["n_labels"],
            encoder=encoder,
        )
        model.classifier = joblib.load(directory / CLASSIFIER_FILE)
        saved_encoder = directory / ENCODER_DIR
        if encoder is None and saved_encoder.exists():
            model._encoder = model._load_encoder(str(saved_encoder), None, True)
        return model

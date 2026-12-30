"""Rerankers score (query, passage) pairs; higher means more relevant."""

import re
from collections.abc import Sequence
from typing import Any, Protocol

RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L6-v2"
RERANKER_REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"


class Reranker(Protocol):
    def score(self, query: str, texts: Sequence[str]) -> list[float]: ...


class CrossEncoderReranker:
    """Loads the model on first use so importing this module stays cheap."""

    def __init__(self, model_name: str = RERANKER_MODEL, revision: str = RERANKER_REVISION) -> None:
        self.model_name = model_name
        self.revision = revision
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from relayops.ml import configure_environment

            configure_environment()
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self.model_name, revision=self.revision)
        return self._model

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        scores = self._load().predict([(query, t) for t in texts], show_progress_bar=False)
        return [float(s) for s in scores]


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


class FakeReranker:
    """Test double: scripted scores in order, else the count of words shared with the query."""

    def __init__(self, scores: Sequence[float] | None = None) -> None:
        self.scores = list(scores) if scores is not None else None

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        if self.scores is not None:
            return self.scores[: len(texts)]
        query_words = _words(query)
        return [float(len(query_words & _words(t))) for t in texts]

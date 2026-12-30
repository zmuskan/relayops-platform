"""Text embedders. Both real models are pinned to a revision and produce 384-d unit vectors."""

import hashlib
from collections.abc import Callable
from typing import Any, Protocol

import numpy as np

EMBEDDING_DIM = 384
# From the bge-small-en-v1.5 model card (revision 5c38ec7c...): for queries only, never passages.
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    id: str
    dim: int

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class SentenceTransformerEmbedder:
    """Loads the model on first use so importing this module stays cheap."""

    def __init__(self, model_name: str, revision: str, query_prefix: str = "") -> None:
        self.model_name = model_name
        self.revision = revision
        self.query_prefix = query_prefix
        self.id = f"{model_name}@{revision}"
        self.dim = EMBEDDING_DIM
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from relayops.ml import configure_environment

            configure_environment()
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, revision=self.revision)
        return self._model

    def _encode(self, texts: list[str]) -> np.ndarray:
        vectors = self._load().encode(texts, normalize_embeddings=True, show_progress_bar=False)
        matrix: np.ndarray = np.asarray(vectors, dtype=np.float32)
        return matrix

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return self._encode(texts)

    def embed_query(self, text: str) -> np.ndarray:
        vector: np.ndarray = self._encode([self.query_prefix + text])[0]
        return vector


class FakeEmbedder:
    """Deterministic hash-based vectors for tests: same text, same unit vector."""

    id = "fake@0"
    dim = EMBEDDING_DIM

    def _vector(self, text: str) -> np.ndarray:
        seed = int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")
        vector = np.random.default_rng(seed).standard_normal(self.dim).astype(np.float32)
        return vector / np.linalg.norm(vector)

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vector(t) for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._vector(text)


EMBEDDERS: dict[str, Callable[[], Embedder]] = {
    "minilm": lambda: SentenceTransformerEmbedder(
        "sentence-transformers/all-MiniLM-L6-v2", "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
    ),
    "bge": lambda: SentenceTransformerEmbedder(
        "BAAI/bge-small-en-v1.5",
        "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        query_prefix=BGE_QUERY_PREFIX,
    ),
}

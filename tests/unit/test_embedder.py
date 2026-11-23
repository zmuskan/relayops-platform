import numpy as np
import pytest

from relayops.ingestion.embedder import (
    BGE_QUERY_PREFIX,
    EMBEDDERS,
    FakeEmbedder,
    SentenceTransformerEmbedder,
)


def test_fake_embedder_deterministic_and_normalised() -> None:
    embedder = FakeEmbedder()

    first = embedder.embed_documents(["refund window", "card block"])
    second = embedder.embed_documents(["refund window", "card block"])

    assert first.shape == (2, 384)
    assert np.array_equal(first, second)
    assert np.allclose(np.linalg.norm(first, axis=1), 1.0)
    assert not np.array_equal(first[0], first[1])
    assert embedder.id == "fake@0"


def test_query_prefix_only_on_queries() -> None:
    seen: list[list[str]] = []

    class Recorder(SentenceTransformerEmbedder):
        def _encode(self, texts: list[str]) -> np.ndarray:
            seen.append(texts)
            return np.zeros((len(texts), 384), dtype=np.float32)

    embedder = Recorder("m", "rev", query_prefix="Q: ")

    embedder.embed_documents(["doc"])
    embedder.embed_query("question")

    assert seen == [["doc"], ["Q: question"]]


def test_embedder_id_is_model_at_revision() -> None:
    assert SentenceTransformerEmbedder("a/b", "abc").id == "a/b@abc"


def test_registry_pins_both_models() -> None:
    minilm, bge = EMBEDDERS["minilm"](), EMBEDDERS["bge"]()

    assert minilm.id == (
        "sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
    )
    assert bge.id == "BAAI/bge-small-en-v1.5@5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    assert BGE_QUERY_PREFIX == "Represent this sentence for searching relevant passages: "


def test_unknown_embedder_name_is_rejected() -> None:
    with pytest.raises(KeyError):
        EMBEDDERS["nope"]

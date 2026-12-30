from pathlib import Path

import pytest
from sqlalchemy import create_engine

from relayops.rag.factory import RagConfig, build_retriever, load_rag_config
from relayops.rag.retrieve import RetrievalError, Retriever

ENGINE = create_engine("postgresql+psycopg://nobody@localhost/none")  # never connected


def test_saved_configuration_builds_a_retriever() -> None:
    config = load_rag_config()

    assert config.embedder == "minilm"
    assert isinstance(build_retriever(ENGINE, config), Retriever)


def test_embedder_other_than_the_evaluated_one_is_refused() -> None:
    config = load_rag_config().model_copy(update={"embedder": "bge"})

    with pytest.raises(RetrievalError, match="threshold was chosen for"):
        build_retriever(ENGINE, config)


def test_unknown_embedder_is_refused() -> None:
    config = RagConfig(embedder="other", embedder_id="x", rerank_min_score=0.0)

    with pytest.raises(RetrievalError, match="unknown embedder"):
        build_retriever(ENGINE, config)


def test_missing_configuration_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_rag_config(tmp_path / "absent.json")

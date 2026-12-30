"""Build the retriever the evaluation chose, from its saved configuration."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine

from relayops.ingestion.embedder import EMBEDDERS
from relayops.rag.rerank import CrossEncoderReranker
from relayops.rag.retrieve import RetrievalError, Retriever

CONFIG_PATH = Path(__file__).resolve().parents[3] / "knowledge" / "evaluation" / "rag_config.json"


class RagConfig(BaseModel):
    """The part of `rag_config.json` that retrieval depends on."""

    model_config = ConfigDict(extra="ignore")

    embedder: str
    embedder_id: str
    rerank_min_score: float


def load_rag_config(path: Path = CONFIG_PATH) -> RagConfig:
    return RagConfig.model_validate_json(path.read_text(encoding="utf-8"))


def build_retriever(engine: Engine, config: RagConfig) -> Retriever:
    """Models load on first use. The threshold is only valid for the embedder it was tuned on."""
    if config.embedder not in EMBEDDERS:
        raise RetrievalError(f"unknown embedder {config.embedder!r} in the retrieval configuration")
    embedder = EMBEDDERS[config.embedder]()
    if embedder.id != config.embedder_id:
        raise RetrievalError(
            f"the retrieval threshold was chosen for {config.embedder_id}, not {embedder.id}"
        )
    return Retriever(engine, embedder, CrossEncoderReranker(), config.rerank_min_score)

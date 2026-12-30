"""Download the two retrieval models once, so the MCP server can run offline.

Run: python tasks.py rag-models
"""

from relayops.ingestion.embedder import EMBEDDERS
from relayops.rag.factory import load_rag_config
from relayops.rag.rerank import CrossEncoderReranker


def main() -> int:
    embedder = EMBEDDERS[load_rag_config().embedder]()
    reranker = CrossEncoderReranker()
    embedder.embed_query("ready")
    reranker.score("ready", ["ready"])
    print(f"ready: {embedder.id}, {reranker.model_name}@{reranker.revision}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

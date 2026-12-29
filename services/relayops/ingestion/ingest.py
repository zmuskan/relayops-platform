"""Load policy documents into knowledge_documents / knowledge_chunks as the DB owner.

Retrieval reads as relay_readonly; only ingestion writes, so it uses the owner URL.
"""

import argparse
import sys
from contextlib import nullcontext
from pathlib import Path

from sqlalchemy import Engine, delete, insert

from relayops.core.config import ConfigError, load_settings
from relayops.db import migrate
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import owner_url_for
from relayops.db.tables import knowledge_chunks, knowledge_documents
from relayops.ingestion.chunking import chunk_document
from relayops.ingestion.documents import DocumentError, PolicyDocument, load_documents
from relayops.ingestion.embedder import EMBEDDERS, Embedder

CORPUS_DIR = Path(__file__).resolve().parents[3] / "knowledge" / "source_documents"


def ingest(engine: Engine, documents: list[PolicyDocument], embedder: Embedder) -> dict[str, int]:
    """Replace all knowledge rows in one transaction, so re-running gives the same state."""
    chunked = [(doc, chunk_document(doc)) for doc in documents]
    texts = [c.content for _, chunks in chunked for c in chunks]
    if not texts:
        raise DocumentError("no policy documents to ingest; existing knowledge is kept")
    vectors = iter(embedder.embed_documents(texts))

    with engine.begin() as conn:
        conn.execute(delete(knowledge_chunks))
        conn.execute(delete(knowledge_documents))
        for doc, chunks in chunked:
            document_id = conn.execute(
                insert(knowledge_documents)
                .values(
                    source_id=doc.source_id,
                    version=doc.version,
                    title=doc.title,
                    effective_date=doc.effective_date,
                    superseded_by_version=doc.superseded_by_version,
                    metadata={"summary": doc.summary},
                )
                .returning(knowledge_documents.c.id)
            ).scalar_one()
            rows = [
                {
                    "document_id": document_id,
                    "section": c.section,
                    "chunk_index": c.chunk_index,
                    "content": c.content,
                    "embedding": next(vectors),
                    "embedder": embedder.id,
                }
                for c in chunks
            ]
            if rows:
                conn.execute(insert(knowledge_chunks), rows)
    return {"documents": len(documents), "chunks": len(texts)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m relayops.ingestion.ingest")
    parser.add_argument("--target", required=True, choices=("dev", "test"))
    parser.add_argument("--embedder", required=True, choices=tuple(EMBEDDERS))
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    engine = create_engine_for(psycopg_url(owner_url_for(settings, args.target)))
    lock = migrate.test_database_lock(engine) if args.target == "test" else nullcontext()
    try:
        with lock:
            counts = ingest(engine, load_documents(CORPUS_DIR), EMBEDDERS[args.embedder]())
    except DocumentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    for name, count in counts.items():
        print(f"{name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Ingestion against the test DB with the fake embedder (no model download).

No `test_database_lock` here: the session setup (tests/integration/conftest.py) already
holds it on another connection, and the advisory lock is not re-entrant across
connections, so taking it again would wait forever.
"""

from collections.abc import Callable

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from relayops.ingestion.chunking import chunk_document
from relayops.ingestion.documents import DocumentError, load_documents
from relayops.ingestion.embedder import FakeEmbedder
from relayops.ingestion.ingest import CORPUS_DIR, ingest

pytestmark = pytest.mark.integration


def count(engine: Engine, table: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608


def test_ingest_writes_documents_and_chunks(owner_engine: Engine) -> None:
    documents = load_documents(CORPUS_DIR)
    expected_chunks = sum(len(chunk_document(d)) for d in documents)

    result = ingest(owner_engine, documents, FakeEmbedder())

    assert result == {"documents": len(documents), "chunks": expected_chunks}
    assert count(owner_engine, "knowledge_documents") == len(documents)
    assert count(owner_engine, "knowledge_chunks") == expected_chunks


def test_ingest_is_idempotent(owner_engine: Engine) -> None:
    documents = load_documents(CORPUS_DIR)

    ingest(owner_engine, documents, FakeEmbedder())
    first = (count(owner_engine, "knowledge_documents"), count(owner_engine, "knowledge_chunks"))
    ingest(owner_engine, documents, FakeEmbedder())
    second = (count(owner_engine, "knowledge_documents"), count(owner_engine, "knowledge_chunks"))

    assert first == second


def test_chunks_record_embedder_id(owner_engine: Engine) -> None:
    ingest(owner_engine, load_documents(CORPUS_DIR), FakeEmbedder())
    with owner_engine.connect() as conn:
        ids = conn.execute(text("SELECT DISTINCT embedder FROM knowledge_chunks")).scalars().all()

    assert ids == ["fake@0"]


def test_readonly_can_read_knowledge_but_not_write(
    owner_engine: Engine, role_engine: Callable[[str], Engine]
) -> None:
    ingest(owner_engine, load_documents(CORPUS_DIR), FakeEmbedder())
    with role_engine("relay_readonly").connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM knowledge_chunks")).scalar_one() > 0
        with pytest.raises(DBAPIError) as exc:
            conn.execute(text("DELETE FROM knowledge_chunks"))

    assert getattr(exc.value.orig, "sqlstate", None) == "42501"


def test_empty_corpus_is_refused_and_keeps_existing_knowledge(owner_engine: Engine) -> None:
    ingest(owner_engine, load_documents(CORPUS_DIR), FakeEmbedder())
    before = count(owner_engine, "knowledge_chunks")

    with pytest.raises(DocumentError, match="no policy"):
        ingest(owner_engine, [], FakeEmbedder())

    assert count(owner_engine, "knowledge_chunks") == before

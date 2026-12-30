from pathlib import Path
from typing import Any, cast

import pytest

from relayops.ingestion.documents import DocumentError, load_document
from tests.unit.test_retrieve import chunk, make_retriever


def test_unknown_method_is_rejected_not_answered_without_the_threshold() -> None:
    retriever = make_retriever(min_score=1e9, hits=[chunk("9", "unrelated")])

    with pytest.raises(ValueError):
        retriever.retrieve("fee", method=cast(Any, "hybrid-rerank"))


@pytest.mark.parametrize("top_k", [0, -1])
def test_non_positive_top_k_is_rejected(top_k: int) -> None:
    with pytest.raises(ValueError):
        make_retriever().retrieve("fee", method="hybrid", top_k=top_k)


@pytest.mark.parametrize(
    ("version", "superseded", "summary"),
    [("two", "null", "s"), ("null", "null", "s"), ("1", "next", "s"), ("1", "null", "[open")],
    ids=["word_version", "null_version", "word_superseded", "bad_yaml"],
)
def test_malformed_front_matter_raises_document_error(
    tmp_path: Path, version: str, superseded: str, summary: str
) -> None:
    path = tmp_path / "p.md"
    path.write_text(
        f"---\nsource_id: P\nversion: {version}\ntitle: T\neffective_date: 2026-01-01\n"
        f"superseded_by_version: {superseded}\nsummary: {summary}\n---\n## A\ntext\n",
        encoding="utf-8",
    )

    with pytest.raises(DocumentError):
        load_document(path)

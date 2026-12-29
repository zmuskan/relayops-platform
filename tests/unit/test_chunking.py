from datetime import date

from relayops.ingestion.chunking import MAX_CHUNK_WORDS, chunk_document
from relayops.ingestion.documents import PolicyDocument, Section


def make_doc(*sections: Section) -> PolicyDocument:
    return PolicyDocument(
        source_id="POL-X",
        version=2,
        title="Test Policy",
        effective_date=date(2026, 1, 1),
        superseded_by_version=None,
        summary="s",
        sections=tuple(sections),
    )


def words(n: int, prefix: str = "w") -> str:
    return " ".join(f"{prefix}{i}" for i in range(n))


def test_one_chunk_per_short_section() -> None:
    doc = make_doc(Section("Eligibility", "Short text."), Section("Steps", "Other text."))

    chunks = chunk_document(doc)

    assert [c.section for c in chunks] == ["Eligibility", "Steps"]
    assert [c.chunk_index for c in chunks] == [0, 1]
    assert chunks[0].content == "Test Policy > Eligibility\n\nShort text."
    assert (chunks[0].source_id, chunks[0].version) == ("POL-X", 2)


def test_long_section_split_on_paragraphs_with_heading() -> None:
    paragraphs = [words(100, "a"), words(100, "b"), words(100, "c")]
    doc = make_doc(Section("Long", "\n\n".join(paragraphs)))

    chunks = chunk_document(doc)

    assert len(chunks) == 2
    for chunk in chunks:
        assert chunk.content.startswith("Test Policy > Long\n\n")
        body = chunk.content.split("\n\n", 1)[1]
        assert len(body.split()) <= MAX_CHUNK_WORDS
    assert chunks[0].content.endswith(paragraphs[1])
    assert chunks[1].content.endswith(paragraphs[2])
    assert [c.chunk_index for c in chunks] == [0, 1]


def test_chunk_never_spans_sections() -> None:
    doc = make_doc(Section("One", words(50, "x")), Section("Two", words(50, "y")))

    chunks = chunk_document(doc)

    assert len(chunks) == 2
    assert "y0" not in chunks[0].content
    assert "x0" not in chunks[1].content


def test_single_oversized_paragraph_is_split_by_words() -> None:
    doc = make_doc(Section("Huge", words(500)))

    chunks = chunk_document(doc)

    assert len(chunks) == 3
    assert all(len(c.content.split("\n\n", 1)[1].split()) <= MAX_CHUNK_WORDS for c in chunks)

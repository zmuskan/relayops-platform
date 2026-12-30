"""Split policy documents into retrieval chunks, one or more per `##` section."""

from dataclasses import dataclass

from relayops.ingestion.documents import PolicyDocument

MAX_CHUNK_WORDS = 220


@dataclass(frozen=True)
class Chunk:
    source_id: str
    version: int
    section: str
    chunk_index: int
    content: str


def _split_oversized(paragraph: str) -> list[str]:
    """A paragraph longer than the limit is cut by words (rare; keeps the limit hard)."""
    words = paragraph.split()
    return [" ".join(words[i : i + MAX_CHUNK_WORDS]) for i in range(0, len(words), MAX_CHUNK_WORDS)]


def _pieces(text: str) -> list[str]:
    """Pack whole paragraphs into pieces of at most MAX_CHUNK_WORDS words."""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    units: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph.split()) > MAX_CHUNK_WORDS:
            units.extend(_split_oversized(paragraph))
        else:
            units.append(paragraph)
    pieces: list[str] = []
    current: list[str] = []
    current_words = 0
    for unit in units:
        unit_words = len(unit.split())
        if current and current_words + unit_words > MAX_CHUNK_WORDS:
            pieces.append("\n\n".join(current))
            current, current_words = [], 0
        current.append(unit)
        current_words += unit_words
    if current:
        pieces.append("\n\n".join(current))
    return pieces


def chunk_document(doc: PolicyDocument) -> list[Chunk]:
    """Chunks never cross sections; each carries `title > section` so it stands alone."""
    chunks: list[Chunk] = []
    for section in doc.sections:
        for piece in _pieces(section.text):
            chunks.append(
                Chunk(
                    source_id=doc.source_id,
                    version=doc.version,
                    section=section.heading,
                    chunk_index=len(chunks),
                    content=f"{doc.title} > {section.heading}\n\n{piece}",
                )
            )
    return chunks

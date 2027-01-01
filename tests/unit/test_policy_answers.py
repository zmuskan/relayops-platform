"""The fixed answers to policy questions, compared with the policies they were written from."""

import re
from pathlib import Path

import pytest

from relayops.agent.policy_answers import ANSWERS, answer_for
from relayops.agent.reply import IF_NOT_ANSWERED, NO_FIXED_ANSWER, policy_reply
from relayops.ingestion.chunking import Chunk, chunk_document
from relayops.ingestion.documents import load_documents
from relayops.rag.generate import Citation
from relayops.rag.retrieve import RetrievedChunk

SOURCES = Path(__file__).resolve().parents[2] / "knowledge" / "source_documents"
CURRENT = [
    (Citation(c.source_id, c.version, c.section), c)
    for doc in load_documents(SOURCES)
    if doc.superseded_by_version is None
    for c in chunk_document(doc)
]
UPI = Citation("POL-LIMITS", 1, "UPI limit")


def found(chunk: Chunk, **changes: object) -> RetrievedChunk:
    values = {
        "chunk_id": "1",
        "source_id": chunk.source_id,
        "version": chunk.version,
        "section": chunk.section,
        "content": chunk.content,
        "score": 1.0,
        "rank": 1,
    }
    return RetrievedChunk.model_validate(values | changes)


@pytest.mark.parametrize("section", ANSWERS, ids=str)
def test_every_answer_belongs_to_an_unchanged_current_section(section: Citation) -> None:
    """Fails when a policy is edited: compare the answer with the new text, then renew it."""
    [chunk] = [c for s, c in CURRENT if s == section]

    assert answer_for([found(chunk)]) == (section, ANSWERS[section].text)


@pytest.mark.parametrize("section", ANSWERS, ids=str)
def test_every_number_in_an_answer_is_in_its_section(section: Citation) -> None:
    [content] = [c.content for s, c in CURRENT if s == section]
    numbers = re.compile(r"₹?\d[\d,]*")

    assert set(numbers.findall(ANSWERS[section].text)) <= set(numbers.findall(content))


def test_an_answer_is_not_used_for_changed_or_invented_text() -> None:
    [upi] = [c for s, c in CURRENT if s == UPI]

    assert answer_for([found(upi, content=upi.content + " Refunds are automatic.")]) is None
    assert answer_for([found(upi, version=2)]) is None
    assert answer_for([found(upi, section="Automatic approval")]) is None


def test_only_the_best_ranked_section_answers() -> None:
    """A lower one is usually about something else. Staff reply instead."""
    [staff] = [c for s, c in CURRENT if s == Citation("POL-LIMITS", 1, "Customer communication")]
    [upi] = [c for s, c in CURRENT if s == UPI]

    assert answer_for([found(staff), found(upi)]) is None
    assert answer_for([found(upi, content="edited"), found(upi)]) is None
    assert answer_for([]) is None


def test_the_reply_always_offers_a_person() -> None:
    assert policy_reply("Our target is 3 days.").endswith(IF_NOT_ANSWERED)
    assert policy_reply(None).endswith(NO_FIXED_ANSWER)

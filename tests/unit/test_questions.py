"""The labelled retrieval question set (knowledge/evaluation/questions.jsonl)."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

from relayops.ingestion.documents import PolicyDocument, load_documents

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ROOT / "knowledge" / "evaluation" / "questions.jsonl"
TAGS = {"version_trap", "paraphrase", "multi_section", "unanswerable", "direct"}


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    relevant: list[dict[str, str]]
    cite_version: int | None
    answerable: bool
    tags: list[str]


@pytest.fixture(scope="module")
def questions() -> list[Question]:
    lines = QUESTIONS.read_text(encoding="utf-8").splitlines()
    return [Question(**json.loads(line)) for line in lines if line.strip()]


@pytest.fixture(scope="module")
def current_sections() -> dict[str, set[str]]:
    docs: list[PolicyDocument] = load_documents(ROOT / "knowledge" / "source_documents")
    return {
        d.source_id: {s.heading for s in d.sections}
        for d in docs
        if d.superseded_by_version is None
    }


def split(question: str) -> str:
    """dev / test assignment, stable across edits of other questions."""
    return "dev" if hashlib.sha256(question.encode("utf-8")).digest()[-1] % 2 == 0 else "test"


def test_schema(questions: list[Question]) -> None:
    ids = [q.id for q in questions]
    assert len(ids) == len(set(ids))
    for q in questions:
        assert set(q.tags) <= TAGS, q.id
        assert all(set(label) == {"source_id", "section"} for label in q.relevant), q.id


def test_at_least_40_answerable_and_8_unanswerable(questions: list[Question]) -> None:
    answerable = [q for q in questions if q.answerable]
    unanswerable = [q for q in questions if not q.answerable]

    assert len(answerable) >= 40
    assert len(unanswerable) >= 8
    assert all(not q.relevant and "unanswerable" in q.tags for q in unanswerable)


def test_every_label_points_to_an_existing_current_section(
    questions: list[Question], current_sections: dict[str, set[str]]
) -> None:
    for q in questions:
        for label in q.relevant:
            assert label["section"] in current_sections[label["source_id"]], (q.id, label)


def test_version_traps_cite_v2(questions: list[Question]) -> None:
    traps = [q for q in questions if "version_trap" in q.tags]

    assert len(traps) >= 3
    for q in traps:
        assert q.cite_version == 2
        assert all(label["source_id"] == "POL-DISPUTE" for label in q.relevant)


def test_dev_test_split_is_stable_and_both_nonempty(questions: list[Question]) -> None:
    parts = {split(str(q.question)) for q in questions if q.answerable}
    unanswerable_parts = {split(str(q.question)) for q in questions if not q.answerable}

    assert parts == {"dev", "test"}
    assert unanswerable_parts == {"dev", "test"}


def test_no_question_copies_a_document_sentence_verbatim(
    questions: list[Question],
) -> None:
    """Questions sharing 8+ consecutive words with a document flatter keyword search."""
    corpus = " ".join(
        d.full_text().lower() for d in load_documents(ROOT / "knowledge" / "source_documents")
    )
    corpus_words = re.findall(r"[a-z0-9₹,]+", corpus)
    grams = {" ".join(corpus_words[i : i + 8]) for i in range(len(corpus_words) - 7)}
    for q in questions:
        words = re.findall(r"[a-z0-9₹,]+", str(q.question).lower())
        for i in range(len(words) - 7):
            assert " ".join(words[i : i + 8]) not in grams, q.id


def test_paraphrase_share(questions: list[Question]) -> None:
    answerable = [q for q in questions if q.answerable]
    paraphrased = [q for q in answerable if "paraphrase" in q.tags]

    assert len(paraphrased) >= 0.3 * len(answerable)

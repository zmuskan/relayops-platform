"""Stateset mapping, loss wording, unanswerable questions and the size of prompts."""

import json
from pathlib import Path
from typing import Any

import pytest

from relayops.core.llm import FakeLLM
from relayops.data.pinned import DatasetIntegrityError
from relayops.evaluation import language, stateset
from relayops.evaluation.agent_eval import main as eval_agent
from relayops.evaluation.scenarios import load_scenarios
from relayops.evaluation.usage import CHARS_PER_TOKEN, PromptSizes
from relayops.ingestion.chunking import chunk_document
from relayops.ingestion.documents import load_documents
from relayops.rag.evaluate import Question
from relayops.rag.retrieve import RetrievalResult, RetrievedChunk

SOURCES = Path(__file__).resolve().parents[2] / "knowledge" / "source_documents"


def row(number: int, intent: str, resolution: str) -> dict[str, Any]:
    return {"id": f"{intent}-{number:04}", "intent": intent, "expected_resolution": resolution}


ROWS = [
    row(2, "billing", "Hold it, escalate it to the fraud team, and advise the customer."),
    row(12, "billing", "Confirm the duplicate $1 charge."),
    row(6, "billing", "The second is a pending authorization hold."),
    row(1, "billing", "The code had expired."),
    row(1, "shipping", "Confirm the duplicate parcel."),
]


def test_only_bank_like_conversations_fit_and_each_has_a_scenario() -> None:
    report = stateset.mapping(ROWS, load_scenarios())

    assert [(f["rows"], len(f["scenarios"])) for f in report["fitting"]] == [(1, 1)] * 3
    assert {n["intent"]: n["rows"] for n in report["not_fitting"]} == {"billing": 1, "shipping": 1}
    assert "3 of 5 conversations" in stateset.render(report, "abc")


def test_a_scenario_from_a_row_that_does_not_fit_is_refused() -> None:
    with pytest.raises(ValueError, match="do not fit"):
        stateset.mapping(ROWS[3:], load_scenarios())


def test_a_changed_dataset_is_refused(tmp_path: Path) -> None:
    with pytest.raises(DatasetIntegrityError):
        stateset.download(tmp_path, lambda _: b"{}")

    assert list(tmp_path.iterdir()) == []


def test_no_known_wording_of_a_lost_card_gets_it_unblocked_and_none_is_a_false_alarm() -> None:
    """The set the word lists were written for. The other set is only measured."""
    unblock, *_ = language.loss_wording(language.load_loss_wording())

    assert (unblock["set"], unblock["read_as"]) == ("loss_wording", "request to unblock a card")
    assert (unblock["missed"], unblock["false_alarms"]) == ([], [])


def test_refusals_name_what_was_answered_anyway() -> None:
    def search(question: str) -> RetrievalResult:
        known = question == "b"
        return RetrievalResult(chunks=[], sufficient=known, top_score=0.5, method="vector")

    found = language.refusals(search, ["a", "b"])

    assert (found["questions"], found["refused"]) == (2, 1)
    assert found["answered"] == [{"question": "b", "top_score": 0.5}]


def test_the_extra_questions_are_new() -> None:
    folder = language.UNANSWERABLE.parent
    known = (folder / "questions.jsonl").read_text("utf-8").lower()
    lines = language.UNANSWERABLE.read_text("utf-8").splitlines()
    questions = [json.loads(line)["question"] for line in lines]

    assert len(set(questions)) == len(questions) == 20
    assert not [q for q in questions if q.lower() in known]


def test_prompt_sizes_count_what_is_sent() -> None:
    sizes = PromptSizes(FakeLLM([{"a": 1}]))

    sizes.complete_json("s" * 400, "u" * 400, {"properties": {}}, max_tokens=10)

    estimate = sizes.estimate(1)
    expected = (800 + len('{"properties": {}}')) / CHARS_PER_TOKEN
    assert estimate["input_tokens_per_attempt"] == round(expected)
    assert estimate["turns_per_attempt"] == 1


@pytest.mark.parametrize("runs", ["0", "-1", "many"])
def test_eval_agent_refuses_a_useless_number_of_runs(runs: str) -> None:
    with pytest.raises(SystemExit):
        eval_agent(["--runs", runs])


def test_eval_agent_never_builds_a_paid_client() -> None:
    """Even a key in `.env` must not lead to a bill."""
    source = Path(eval_agent.__code__.co_filename).read_text("utf-8")

    assert "OpenAIClient" not in source
    assert "llm_from_settings" not in source


def test_fixed_answers_count_right_wrong_and_missing_sections() -> None:
    upi = next(
        c
        for d in load_documents(SOURCES)
        for c in chunk_document(d)
        if (c.source_id, c.section) == ("POL-LIMITS", "UPI limit")
    )
    chunk = RetrievedChunk(
        chunk_id="1",
        source_id=upi.source_id,
        version=upi.version,
        section=upi.section,
        content=upi.content,
        score=1.0,
        rank=1,
    )

    def search(question: str) -> RetrievalResult:
        chunks = [] if question == "missing" else [chunk]
        return RetrievalResult(chunks=chunks, sufficient=True, top_score=1.0, method="vector")

    def question(text: str, section: str) -> Question:
        return Question(text, text, frozenset({("POL-LIMITS", section)}), True, ())

    found = language.fixed_answers(
        search,
        [question("right", "UPI limit"), question("wrong", "Scope"), question("missing", "Scope")],
    )

    assert (found["questions"], found["from_the_right_section"]) == (3, 1)
    assert [a["question"] for a in found["from_another_section"]] == ["wrong"]
    assert found["left_to_staff"] == ["missing"]

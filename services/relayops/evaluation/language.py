"""Measurements on sentences alone: words of loss or theft, and questions about policy."""

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from relayops.agent.policy_answers import answer_for
from relayops.agent.rules import reports_loss
from relayops.agent.state import TicketMessage
from relayops.rag.evaluate import Question
from relayops.rag.retrieve import RetrievalResult

ROOT = Path(__file__).resolve().parents[3]
LOSS_SETS = (
    "loss_wording",
    "loss_wording_heldout",
    "loss_wording_blind",  # written by a reviewer who had not read the word lists
    "loss_wording_untuned",  # written before the lists learnt "cant" for "can't", and not read then
    "loss_wording_pin",  # blocked cards and wrong PINs, half with a hint of loss; never tuned on
    "loss_wording_ordinary",  # transfers, payments and blocked cards without any loss
)
UNANSWERABLE = ROOT / "knowledge" / "evaluation" / "unanswerable_extra.jsonl"
# An unblock hands over a working card, so its tickets are read more strictly than others.
READINGS = {"request to unblock a card": "card_not_working", "intent uncertain": None}


class LossText(BaseModel):
    text: str
    loss: bool


def load_loss_wording(folder: Path = ROOT / "data" / "eval") -> dict[str, list[LossText]]:
    return {
        name: [
            LossText.model_validate(row)
            for row in json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        ]
        for name in LOSS_SETS
    }


def loss_wording(sets: dict[str, list[LossText]]) -> list[dict[str, Any]]:
    """What the word lists miss, and what they stop for nothing.

    The model's own suspicion is not in it: no real model has been asked. Nor is the fixed
    confirmation: a customer whose words were missed gets an unblock proposed only after sending it.
    """

    def message(text: str) -> list[TicketMessage]:
        sent_at = datetime(2026, 1, 1, tzinfo=UTC)  # the rule does not look at it
        return [TicketMessage(sender="customer", body=text, sent_at=sent_at)]

    def stops(text: str, intent: str | None) -> bool:
        return reports_loss(intent, "", message(text))

    return [
        {
            "set": name,
            "read_as": reading,
            "loss_texts": sum(r.loss for r in rows),
            "other_texts": sum(not r.loss for r in rows),
            "missed": [r.text for r in rows if r.loss and not stops(r.text, intent)],
            "false_alarms": [r.text for r in rows if not r.loss and stops(r.text, intent)],
        }
        for name, rows in sets.items()
        for reading, intent in READINGS.items()
    ]


def refusals(
    search: Callable[[str], RetrievalResult], questions: Sequence[str] | None = None
) -> dict[str, Any]:
    """Does the policy search say so when no policy covers the question?"""
    if questions is None:
        lines = UNANSWERABLE.read_text(encoding="utf-8").splitlines()
        questions = [json.loads(line)["question"] for line in lines]
    found = [(q, search(q)) for q in questions]
    return {
        "questions": len(found),
        "refused": sum(not r.sufficient for _, r in found),
        "answered": [{"question": q, "top_score": r.top_score} for q, r in found if r.sufficient],
    }


def fixed_answers(
    search: Callable[[str], RetrievalResult], questions: Sequence[Question]
) -> dict[str, Any]:
    """Which questions that a policy answers get a reviewed answer, and from the right section?

    The right section is not proof that the fixed sentences answer the question.
    """
    other, waiting = [], []
    asked = [q for q in questions if q.answerable]
    for q in asked:
        found = search(q.question)
        answer = answer_for(found.chunks) if found.sufficient else None
        if answer is None:
            waiting.append(q.question)
        elif (answer[0].source_id, answer[0].section) not in q.relevant:
            other.append({"question": q.question, "answered_from": asdict(answer[0])})
    return {
        "questions": len(asked),
        "from_the_right_section": len(asked) - len(other) - len(waiting),
        "from_another_section": other,
        "left_to_staff": waiting,
    }

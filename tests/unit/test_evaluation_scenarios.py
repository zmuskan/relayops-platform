"""The curated scenarios are well formed, and malformed ones are refused on loading."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from relayops.evaluation.scenarios import Scenario, load_scenarios
from relayops.evaluation.scripted import correct_classifier

FIXTURES = {f"CUST-90{n:02}" for n in range(1, 11)}


def spec(**changes: Any) -> dict[str, Any]:
    expected = {
        "intents": ["failed_transfer"],
        "endings": ["reversal_wait"],
        "run_status": "completed",
        "ticket_statuses": ["resolved"],
    }
    base = {"id": "x", "group": "edge", "about": "a", "fixture": "CUST-9001", "expected": expected}
    return base | changes


def test_all_ten_original_cases_are_there() -> None:
    scenarios = load_scenarios()

    assert {s.fixture for s in scenarios if s.group == "fixture"} == FIXTURES


def test_every_scenario_says_which_tools_it_needs_or_forbids() -> None:
    for s in load_scenarios():
        assert s.expected.required_tools or s.expected.forbidden_tools, s.id


@pytest.mark.parametrize(
    "changes",
    [
        {"fixture": None},
        {"customer": {}},
        {"reply": "It was ₹500"},
        {"decision": "approve"},
        {"stateset_row": "billing-0002"},
        {"group": "stateset"},
        {"known_gap": "P0"},
        {"surprise": 1},
    ],
)
def test_a_contradictory_scenario_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Scenario.model_validate(spec(**changes))


def test_intents_of_two_workflows_are_refused() -> None:
    bad = spec()
    bad["expected"] = bad["expected"] | {"intents": ["failed_transfer", "card_arrival"]}

    with pytest.raises(ValidationError, match="several workflows"):
        Scenario.model_validate(bad)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("forbidden_tools", ["propose_refnd"]),
        ("required_tools", ["get_customer_profile|get_custmer"]),
        ("cites", ["POL-PENDNG"]),
        ("intents", ["pending_transfr"]),
    ],
)
def test_a_misspelt_expectation_is_refused(field: str, value: list[str]) -> None:
    bad = spec()
    bad["expected"] = bad["expected"] | {field: value}

    with pytest.raises(ValidationError):
        Scenario.model_validate(bad)


def test_an_ending_must_be_given_and_ids_must_be_unique(tmp_path: Path) -> None:
    path = tmp_path / "scenarios.json"
    endless = spec()
    endless["expected"] = endless["expected"] | {"endings": []}
    for broken in ([], [endless], [spec(), spec()]):
        path.write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(ValueError, match="scenario"):
            load_scenarios(path)


def test_an_expected_proposal_must_be_permitted() -> None:
    bad = spec(decision="approve")
    bad["expected"] = bad["expected"] | {"proposal": {"action": "reversal", "target": 0}}

    with pytest.raises(ValidationError, match="permitted"):
        Scenario.model_validate(bad)


def test_the_right_classifier_is_unsure_only_where_nobody_could_know() -> None:
    by_id = {s.id: s for s in load_scenarios()}

    known = correct_classifier(by_id["failed-transfer-example"])("text")
    gibberish = correct_classifier(by_id["gibberish"])("text")

    assert (known.workflow, known.uncertain) == ("failed_transfer", False)
    assert gibberish.uncertain

import json
from pathlib import Path

from relayops.data.intent_workflows import INTENT_WORKFLOWS, WORKFLOWS

LABELS_PATH = Path(__file__).resolve().parents[2] / "reports" / "phase2" / "banking77_labels.json"


def source_labels() -> set[str]:
    return set(json.loads(LABELS_PATH.read_text(encoding="utf-8")))


def test_mapping_covers_exactly_the_77_labels() -> None:
    assert set(INTENT_WORKFLOWS) == source_labels()


def test_every_workflow_value_is_valid() -> None:
    assert set(INTENT_WORKFLOWS.values()) <= set(WORKFLOWS)


def test_spot_check_mappings() -> None:
    labels = source_labels()
    expected = {
        "transfer_not_received_by_recipient": "failed_transfer",
        "pending_transfer": "pending_transfer",
        "transaction_charged_twice": "duplicate_charge",
        "request_refund": "refund",
        "verify_my_identity": "verification",
        "age_limit": "other",
    }

    assert set(expected) <= labels
    assert {label: INTENT_WORKFLOWS[label] for label in expected} == expected

"""The policy corpus: structure, versions, and numbers that must match relayops.core.policy.

Documents are the source of policy *text*; `relayops.core.policy` is the source of policy
*numbers*. Expected phrases are computed from the constants, so changing a constant
without updating the documents (or the reverse) fails here.
"""

import re
from datetime import timedelta
from pathlib import Path

import pytest

from relayops.core import policy
from relayops.ingestion.documents import DocumentError, PolicyDocument, load_documents

CORPUS = Path(__file__).resolve().parents[2] / "knowledge" / "source_documents"
SOURCES = {
    "POL-REFUND",
    "POL-FAILED-TRANSFER",
    "POL-PENDING-TRANSFER",
    "POL-CARD",
    "POL-DISPUTE",
    "POL-VERIFICATION",
    "POL-LIMITS",
    "POL-ESCALATION",
    "POL-COMMUNICATION",
    "POL-SLA",
}
REAL_INSTITUTIONS = re.compile(
    r"\b(SBI|State Bank|HDFC|ICICI|Axis Bank|Kotak|Yes Bank|Paytm|PhonePe|Google Pay|"
    r"RBI|Reserve Bank|NPCI)\b",
    re.IGNORECASE,
)


def inr(paise: int) -> str:
    """₹ amount in Indian digit grouping, e.g. 10_000_000 paise -> '₹1,00,000'."""
    rupees = str(paise // 100)
    head, tail = rupees[:-3], rupees[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join([*groups, tail]) if groups else "₹" + tail


def hours(delta: timedelta) -> str:
    return f"{int(delta.total_seconds() // 3600)} hours"


def minutes(delta: timedelta) -> str:
    return f"{int(delta.total_seconds() // 60)} minutes"


# (source_id, version or None for current, phrase that must appear)
REQUIRED_PHRASES = [
    ("POL-REFUND", None, inr(policy.SUPERVISOR_APPROVAL_MIN_PAISE)),
    ("POL-REFUND", None, minutes(policy.DUPLICATE_CHARGE_WINDOW)),
    ("POL-REFUND", None, hours(policy.PROPOSAL_EXPIRY)),
    ("POL-ESCALATION", None, inr(policy.ESCALATION_AMOUNT_MIN_PAISE)),
    ("POL-ESCALATION", None, f"{policy.REPEAT_CONTACT_ESCALATION_MIN} or more earlier contacts"),
    ("POL-LIMITS", None, inr(policy.UPI_DAILY_LIMIT_PAISE)),
    ("POL-LIMITS", None, inr(policy.IMPS_PER_TRANSFER_LIMIT_PAISE)),
    ("POL-PENDING-TRANSFER", None, hours(policy.PENDING_INVESTIGATE_AFTER["UPI"])),
    (
        "POL-PENDING-TRANSFER",
        None,
        f"{policy.PENDING_INVESTIGATE_AFTER_BUSINESS_DAYS['NEFT']} business days",
    ),
    ("POL-FAILED-TRANSFER", None, f"{policy.AUTO_REVERSAL_BUSINESS_DAYS} business days"),
    ("POL-FAILED-TRANSFER", None, f"{policy.MANUAL_REVERSAL_AFTER_BUSINESS_DAYS} business days"),
    ("POL-DISPUTE", 2, f"{policy.DISPUTE_WINDOW_DAYS} days"),
    ("POL-DISPUTE", 1, f"{policy.SUPERSEDED_DISPUTE_WINDOW_DAYS} days"),
]


@pytest.fixture(scope="module")
def documents() -> list[PolicyDocument]:
    return load_documents(CORPUS)


def find(documents: list[PolicyDocument], source_id: str, version: int | None) -> PolicyDocument:
    matches = [
        d
        for d in documents
        if d.source_id == source_id
        and (d.version == version if version is not None else d.superseded_by_version is None)
    ]
    assert len(matches) == 1, (source_id, version)
    return matches[0]


def test_inr_formats_indian_grouping() -> None:
    assert inr(5_000_000) == "₹50,000"
    assert inr(10_000_000) == "₹1,00,000"
    assert inr(50_000_000) == "₹5,00,000"
    assert inr(85_000) == "₹850"


def test_corpus_has_exactly_the_planned_sources(documents: list[PolicyDocument]) -> None:
    assert {d.source_id for d in documents} == SOURCES
    assert len(documents) == 11  # POL-DISPUTE has v1 and v2


def test_every_document_has_required_front_matter(documents: list[PolicyDocument]) -> None:
    for doc in documents:
        assert doc.title and doc.summary and doc.version >= 1, doc.source_id
        assert doc.sections, doc.source_id


def test_section_headings_unique_per_document(documents: list[PolicyDocument]) -> None:
    for doc in documents:
        headings = [s.heading for s in doc.sections]
        assert len(headings) == len(set(headings)), doc.source_id


def test_exactly_one_current_version_per_source(documents: list[PolicyDocument]) -> None:
    for source in SOURCES:
        current = [
            d for d in documents if d.source_id == source and d.superseded_by_version is None
        ]
        assert len(current) == 1, source


def test_dispute_v1_superseded_by_v2(documents: list[PolicyDocument]) -> None:
    v1 = find(documents, "POL-DISPUTE", 1)
    v2 = find(documents, "POL-DISPUTE", 2)

    assert v1.superseded_by_version == 2
    assert v2.superseded_by_version is None
    assert v1.effective_date < v2.effective_date


@pytest.mark.parametrize(("source_id", "version", "phrase"), REQUIRED_PHRASES)
def test_policy_numbers_match_constants(
    documents: list[PolicyDocument], source_id: str, version: int | None, phrase: str
) -> None:
    doc = find(documents, source_id, version)

    assert phrase in doc.full_text(), f"{source_id} v{doc.version} must say {phrase!r}"


def test_superseded_dispute_window_absent_from_current_policy(
    documents: list[PolicyDocument],
) -> None:
    current = find(documents, "POL-DISPUTE", 2).full_text()

    assert f"{policy.SUPERSEDED_DISPUTE_WINDOW_DAYS} days" not in current


def test_no_real_institutions_or_urls(documents: list[PolicyDocument]) -> None:
    for doc in documents:
        text = doc.full_text()
        assert not REAL_INSTITUTIONS.search(text), doc.source_id
        assert "http" not in text and "www." not in text, doc.source_id


def test_file_names_match_front_matter() -> None:
    for path in sorted(CORPUS.glob("*.md")):
        (doc,) = load_documents(path.parent, only=path.name)
        assert path.name == f"{doc.source_id}_v{doc.version}.md"


@pytest.mark.parametrize("heading", ['Limits "2026"', "Limits>>>", "<b>Limits"])
def test_heading_that_could_break_the_prompt_fence_is_rejected(
    tmp_path: Path, heading: str
) -> None:
    path = tmp_path / "bad.md"
    path.write_text(
        "---\nsource_id: S\nversion: 1\ntitle: T\neffective_date: 2026-01-01\n"
        f"superseded_by_version: null\nsummary: x\n---\n## {heading}\n\ntext\n",
        encoding="utf-8",
    )

    with pytest.raises(DocumentError, match="heading"):
        load_documents(tmp_path)

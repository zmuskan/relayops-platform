"""The policy sections the rules implement, by exact version.

A rule cites the text it was written from. When a policy gets a new version, the check
below fails until someone has compared the rule with the new text and updated it here.
"""

from collections.abc import Sequence

from sqlalchemy import Connection, select, tuple_

from relayops.agent.state import Rule
from relayops.db.tables import knowledge_chunks, knowledge_documents
from relayops.rag.generate import Citation
from relayops.rag.retrieve import RetrievedChunk

REVERSAL = Citation("POL-FAILED-TRANSFER", 1, "Manual reversal proposal")
AUTO_REVERSAL = Citation("POL-FAILED-TRANSFER", 1, "Automatic reversal expectation")
CONFIRM_DEBIT = Citation("POL-FAILED-TRANSFER", 1, "Confirm the debit")
TRANSFER_STATUS = Citation("POL-FAILED-TRANSFER", 1, "Scope and status")
PENDING_24H = Citation("POL-PENDING-TRANSFER", 1, "UPI and IMPS waiting period")
PENDING_NEFT = Citation("POL-PENDING-TRANSFER", 1, "NEFT waiting period")
PENDING_MATCH = Citation("POL-PENDING-TRANSFER", 1, "Investigation boundaries")
DUPLICATE = Citation("POL-REFUND", 1, "Duplicate card charges")
REMEDY = Citation("POL-REFUND", 1, "Eligibility and evidence")
WRONG_PIN = Citation("POL-CARD", 1, "Wrong PIN attempts")
CARD_STATUS = Citation("POL-CARD", 1, "Card status checks")
FRAUD_HOLD = Citation("POL-CARD", 1, "Suspected fraud hold")
DISPUTE_WINDOW = Citation("POL-DISPUTE", 2, "Filing window")
DISPUTE_REVIEW = Citation("POL-DISPUTE", 2, "Review and outcomes")
VERIFY = Citation("POL-VERIFICATION", 1, "Customer next steps")
EVIDENCE = Citation("POL-ESCALATION", 1, "Evidence and confidence")
CLOSED = Citation("POL-ESCALATION", 1, "Rejected and expired proposals")
CONTACTS = Citation("POL-ESCALATION", 1, "Amount and contact history")
SPECIALIST = Citation("POL-ESCALATION", 1, "Specialist and safety routes")

BASIS: dict[Rule, tuple[Citation, ...]] = {
    "suspected_fraud": (FRAUD_HOLD, SPECIALIST),
    "ask_details": (PENDING_MATCH,),
    "ask_which_transaction": (PENDING_MATCH,),
    "ask_which_card": (CARD_STATUS,),
    "ask_card_confirmation": (WRONG_PIN,),
    "card_not_confirmed": (WRONG_PIN, EVIDENCE),
    "ask_verification": (VERIFY,),
    "evidence_gap": (EVIDENCE,),
    "no_match": (CONTACTS,),
    "many_duplicates": (DUPLICATE, EVIDENCE),
    "not_covered": (EVIDENCE,),
    "closed_proposal": (CLOSED,),
    "already_returned": (CONFIRM_DEBIT,),
    "no_debit": (CONFIRM_DEBIT,),
    "reversal_wait": (AUTO_REVERSAL,),
    "reversal_overdue": (AUTO_REVERSAL, REVERSAL),
    "reversal_due": (REVERSAL,),
    "refund_due": (DUPLICATE,),
    "unblock_due": (WRONG_PIN,),
    "pending_wait": (PENDING_24H,),  # NEFT: see rules.py
    "pending_overdue": (PENDING_24H,),
    "dispute_review": (DISPUTE_WINDOW, DISPUTE_REVIEW),
    "dispute_too_late": (DISPUTE_WINDOW,),
    "completed": (TRANSFER_STATUS,),
    "policy_answer": (),  # cites the section of its fixed answer
    "no_policy": (EVIDENCE,),
}

CITED_BY_RULES: frozenset[Citation] = frozenset(c for basis in BASIS.values() for c in basis) | {
    PENDING_NEFT,
    REMEDY,
}


class PolicyOutdated(Exception):
    """A rule cites a policy section that is not stored, or is no longer current."""


def load_sections(conn: Connection, wanted: Sequence[Citation]) -> list[RetrievedChunk]:
    """The current text of exactly these sections, in the order asked for."""
    rows = conn.execute(
        select(
            knowledge_chunks.c.id,
            knowledge_documents.c.source_id,
            knowledge_documents.c.version,
            knowledge_chunks.c.section,
            knowledge_chunks.c.content,
        )
        .join(knowledge_documents, knowledge_chunks.c.document_id == knowledge_documents.c.id)
        .where(
            knowledge_documents.c.superseded_by_version.is_(None),
            tuple_(
                knowledge_documents.c.source_id,
                knowledge_documents.c.version,
                knowledge_chunks.c.section,
            ).in_([(c.source_id, c.version, c.section) for c in wanted]),
        )
        .order_by(knowledge_chunks.c.chunk_index)
    ).all()
    order = {c: i for i, c in enumerate(wanted)}
    ordered = sorted(rows, key=lambda r: order[Citation(r.source_id, r.version, r.section)])
    return [
        RetrievedChunk(
            chunk_id=str(r.id),
            source_id=r.source_id,
            version=r.version,
            section=r.section,
            content=r.content,
            score=1.0,
            rank=rank,
        )
        for rank, r in enumerate(ordered, start=1)
    ]


def check_policies_current(conn: Connection) -> None:
    """Raise PolicyOutdated unless every section the rules cite is stored and current."""
    found = {
        Citation(c.source_id, c.version, c.section)
        for c in load_sections(conn, sorted(CITED_BY_RULES, key=str))
    }
    missing = sorted(f"{c.source_id} v{c.version} / {c.section}" for c in CITED_BY_RULES - found)
    if missing:
        raise PolicyOutdated(f"rules cite policy sections that are not current: {missing}")

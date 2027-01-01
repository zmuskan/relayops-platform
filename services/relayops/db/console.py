"""Queries behind the support console: the ticket queue, one customer's records, proposals.

Read-only, except `assign_ticket`. Runs as `relay_app`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from sqlalchemy import (
    ColumnElement,
    Connection,
    Engine,
    Row,
    Select,
    and_,
    case,
    exists,
    func,
    insert,
    or_,
    select,
    update,
)

from relayops.db.tables import (
    accounts,
    action_proposals,
    agent_runs,
    approvals,
    audit_events,
    cards,
    customers,
    escalations,
    intents,
    knowledge_chunks,
    knowledge_documents,
    staff,
    tickets,
    transactions,
)

PriorityLevel = Literal["high", "medium", "unassessed", "normal"]
PriorityReason = Literal[
    "suspected_fraud",
    "high_amount",
    "awaiting_approval",
    "escalated",
    "not_assessed",
    "nothing_flagged",
]
Classification = Literal["classified", "uncertain", "unclassified"]
TicketSort = Literal["newest", "oldest", "priority"]

# Most urgent first: the order of this table is the order of the queue.
PRIORITY_OF: Mapping[PriorityReason, PriorityLevel] = MappingProxyType(
    {
        "suspected_fraud": "high",
        "high_amount": "high",
        "awaiting_approval": "medium",
        "escalated": "medium",
        "not_assessed": "unassessed",
        "nothing_flagged": "normal",
    }
)
ASSESSED = ("awaiting_approval", "completed", "escalated")  # run states that looked at the ticket
MAX_TRANSACTIONS = 25
MAX_OTHER_TICKETS = 20


class UnknownRecord(Exception):
    """`what` names the kind of record that does not exist."""

    def __init__(self, what: str) -> None:
        super().__init__(f"{what} not found")
        self.what = what


def _escalated_for(*reasons: str) -> ColumnElement[bool]:
    query = select(escalations.c.id).where(escalations.c.ticket_id == tickets.c.id)
    return exists(query.where(escalations.c.reason.in_(reasons)) if reasons else query)


# The one definition of priority (docs/api/contracts.md). NULL for a resolved ticket.
PRIORITY_REASON = case(
    (tickets.c.status == "resolved", None),
    (_escalated_for("suspected_fraud"), "suspected_fraud"),
    (_escalated_for("high_amount"), "high_amount"),
    (tickets.c.status == "awaiting_approval", "awaiting_approval"),
    (or_(tickets.c.status == "escalated", _escalated_for()), "escalated"),
    (
        ~exists(
            select(agent_runs.c.id).where(
                agent_runs.c.ticket_id == tickets.c.id, agent_runs.c.status.in_(ASSESSED)
            )
        ),
        "not_assessed",
    ),
    else_="nothing_flagged",
)

CLASSIFICATION = case(
    (tickets.c.intent_confidence.is_(None), "unclassified"),
    (tickets.c.intent_id.is_(None), "uncertain"),
    else_="classified",
)


@dataclass(frozen=True)
class TicketFilter:
    status: str | None = None
    workflow: str | None = None
    classification: Classification | None = None
    priority: PriorityLevel | None = None
    assigned_to: int | None = None
    unassigned: bool = False
    search: str | None = None


def _last_run(column: ColumnElement[Any]) -> ColumnElement[Any]:
    return (
        select(column)
        .where(agent_runs.c.ticket_id == tickets.c.id)
        .order_by(agent_runs.c.started_at.desc(), agent_runs.c.id)
        .limit(1)
        .scalar_subquery()
    )


def _tickets() -> Select[Any]:
    return (
        select(
            tickets,
            customers.c.customer_code,
            customers.c.full_name.label("customer_name"),
            intents.c.label.label("intent"),
            intents.c.workflow,
            CLASSIFICATION.label("classification"),
            PRIORITY_REASON.label("priority_reason"),
            staff.c.staff_code,
            staff.c.full_name.label("staff_name"),
            staff.c.role.label("staff_role"),
            _last_run(agent_runs.c.id).label("last_run_id"),
            _last_run(agent_runs.c.status).label("last_run_status"),
        )
        .join(customers, customers.c.id == tickets.c.customer_id)
        .outerjoin(intents, intents.c.id == tickets.c.intent_id)
        .outerjoin(staff, staff.c.id == tickets.c.assigned_staff_id)
    )


def _conditions(wanted: TicketFilter) -> list[ColumnElement[bool]]:
    found: list[ColumnElement[bool]] = []
    if wanted.status is not None:
        found.append(tickets.c.status == wanted.status)
    if wanted.workflow is not None:
        found.append(intents.c.workflow == wanted.workflow)
    if wanted.classification is not None:
        found.append(CLASSIFICATION.in_([wanted.classification]))
    if wanted.priority is not None:
        reasons = [r for r, level in PRIORITY_OF.items() if level == wanted.priority]
        found.append(PRIORITY_REASON.in_(reasons))
    if wanted.assigned_to is not None:
        found.append(tickets.c.assigned_staff_id == wanted.assigned_to)
    if wanted.unassigned:
        found.append(tickets.c.assigned_staff_id.is_(None))
    if wanted.search:
        searched = (
            tickets.c.ticket_code,
            tickets.c.subject,
            customers.c.customer_code,
            customers.c.full_name,
        )
        found.append(or_(*(c.icontains(wanted.search, autoescape=True) for c in searched)))
    return found


def _order(sort: TicketSort) -> list[ColumnElement[Any]]:
    newest: list[ColumnElement[Any]] = [tickets.c.opened_at.desc(), tickets.c.id.desc()]
    if sort == "oldest":
        return [tickets.c.opened_at.asc(), tickets.c.id.asc()]
    if sort == "priority":
        ranks = {reason: rank for rank, reason in enumerate(PRIORITY_OF)}
        return [case(ranks, value=PRIORITY_REASON, else_=len(ranks)), *newest]
    return newest


def count_rows(conn: Connection, query: Select[Any]) -> int:
    return int(conn.execute(select(func.count()).select_from(query.subquery())).scalar_one())


def ticket_page(
    conn: Connection, wanted: TicketFilter, sort: TicketSort, limit: int, offset: int
) -> tuple[Sequence[Row[Any]], int]:
    query = _tickets().where(*_conditions(wanted))
    counted = (
        select(tickets.c.id)
        .join(customers, customers.c.id == tickets.c.customer_id)
        .outerjoin(intents, intents.c.id == tickets.c.intent_id)
        .where(*_conditions(wanted))
    )
    rows = conn.execute(query.order_by(*_order(sort)).limit(limit).offset(offset)).all()
    return rows, count_rows(conn, counted)


def ticket_by_id(conn: Connection, ticket_id: int) -> Row[Any]:
    row = conn.execute(_tickets().where(tickets.c.id == ticket_id)).one_or_none()
    if row is None:
        raise UnknownRecord("ticket")
    return row


def assign_ticket(app: Engine, ticket_id: int, staff_id: int | None, changed_by: int) -> None:
    """Change who looks after a ticket. The last change wins; every change is audited."""
    with app.begin() as conn:
        known = {changed_by} if staff_id is None else {changed_by, staff_id}
        found = set(conn.execute(select(staff.c.id).where(staff.c.id.in_(known))).scalars())
        if found != known:
            raise UnknownRecord("staff")
        ticket = conn.execute(
            select(tickets.c.ticket_code, tickets.c.assigned_staff_id)
            .where(tickets.c.id == ticket_id)
            .with_for_update()
        ).one_or_none()
        if ticket is None:
            raise UnknownRecord("ticket")
        if ticket.assigned_staff_id == staff_id:
            return
        conn.execute(
            update(tickets).where(tickets.c.id == ticket_id).values(assigned_staff_id=staff_id)
        )
        payload = {
            # The code too: ids are used again after a rebuild, and this table is kept.
            "ticket_id": ticket_id,
            "ticket_code": ticket.ticket_code,
            "from_staff_id": ticket.assigned_staff_id,
            "to_staff_id": staff_id,
            "changed_by": changed_by,
        }
        conn.execute(
            insert(audit_events).values(
                actor="console", event_type="ticket.assigned", payload=payload
            )
        )


def staff_members(conn: Connection) -> Sequence[Row[Any]]:
    return conn.execute(select(staff).order_by(staff.c.id)).all()


def recent_transactions(conn: Connection, customer_id: int) -> Sequence[Row[Any]]:
    """Newest first, over all of the customer's accounts."""
    return conn.execute(
        _with_credit()
        .where(accounts.c.customer_id == customer_id)
        .order_by(transactions.c.created_at.desc(), transactions.c.id.desc())
        .limit(MAX_TRANSACTIONS)
    ).all()


def _with_credit() -> Select[Any]:
    """Transactions with the account and, if the money went back, the credit that did it."""
    credit = transactions.alias("credit")
    return (
        select(
            transactions,
            transactions.c.id.label("transaction_id"),
            accounts.c.account_number,
            credit.c.id.label("reversed_by_transaction_id"),
        )
        .join(accounts, accounts.c.id == transactions.c.account_id)
        .outerjoin(credit, credit.c.reverses_transaction_id == transactions.c.id)
    )


def other_tickets(conn: Connection, customer_id: int, ticket_id: int) -> Sequence[Row[Any]]:
    query = select(tickets).where(tickets.c.customer_id == customer_id, tickets.c.id != ticket_id)
    return conn.execute(
        query.order_by(tickets.c.opened_at.desc(), tickets.c.id.desc()).limit(MAX_OTHER_TICKETS)
    ).all()


def proposals() -> Select[Any]:
    return (
        select(
            action_proposals,
            tickets.c.ticket_code,
            customers.c.customer_code,
            customers.c.full_name.label("customer_name"),
            customers.c.kyc_status,
            approvals.c.decided_at,
            staff.c.full_name.label("decided_by"),
        )
        .join(tickets, tickets.c.id == action_proposals.c.ticket_id)
        .join(customers, customers.c.id == tickets.c.customer_id)
        .outerjoin(approvals, approvals.c.proposal_id == action_proposals.c.id)
        .outerjoin(staff, staff.c.id == approvals.c.staff_id)
    )


def proposal_page(
    conn: Connection, status: str, limit: int, offset: int
) -> tuple[Sequence[Row[Any]], int]:
    """Waiting proposals oldest first, because they expire. Past ones newest first."""
    pending = action_proposals.c.status == "pending_approval"
    condition = ~pending if status == "decided" else action_proposals.c.status == status
    created = action_proposals.c.created_at
    order = (
        (created, action_proposals.c.id)
        if status == "pending_approval"
        else (created.desc(), action_proposals.c.id.desc())
    )
    query = proposals().where(condition)
    rows = conn.execute(query.order_by(*order).limit(limit).offset(offset)).all()
    return rows, count_rows(conn, select(action_proposals.c.id).where(condition))


def proposal_by_id(conn: Connection, proposal_id: int) -> Row[Any]:
    row = conn.execute(proposals().where(action_proposals.c.id == proposal_id)).one_or_none()
    if row is None:
        raise UnknownRecord("proposal")
    return row


def transaction_by_id(conn: Connection, transaction_id: int) -> Row[Any]:
    return conn.execute(_with_credit().where(transactions.c.id == transaction_id)).one()


def card_by_id(conn: Connection, card_id: int) -> Row[Any]:
    query = select(cards, cards.c.id.label("card_id")).where(cards.c.id == card_id)
    return conn.execute(query).one()


def runs_waiting_on(conn: Connection, proposal_id: int) -> Sequence[Row[Any]]:
    """Every run tied to this proposal: a later run can wait on one an earlier run made."""
    query = select(agent_runs).where(agent_runs.c.awaiting_proposal_id == proposal_id)
    return conn.execute(query.order_by(agent_runs.c.started_at)).all()


def policy_document(conn: Connection, source_id: str, version: int) -> Row[Any]:
    row = conn.execute(
        select(knowledge_documents).where(
            and_(
                knowledge_documents.c.source_id == source_id,
                knowledge_documents.c.version == version,
            )
        )
    ).one_or_none()
    if row is None:
        raise UnknownRecord("policy")
    return row


def policy_chunks(conn: Connection, document_id: int) -> Sequence[Row[Any]]:
    query: Select[Any] = select(knowledge_chunks.c.section, knowledge_chunks.c.content)
    return conn.execute(
        query.where(knowledge_chunks.c.document_id == document_id).order_by(
            knowledge_chunks.c.chunk_index
        )
    ).all()

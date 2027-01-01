"""Customer-scoped reads and writes around the investigation. Runs as `relay_app`.

`customer_id` always comes from the ticket row. The details a customer gives only narrow a
search among that customer's own debits; they can never reach another customer's.
"""

from datetime import datetime, time, timedelta

from sqlalchemy import ColumnElement, Connection, and_, exists, func, or_, select, update

from relayops.agent.rules import gave_another_answer, loss_in_other_ticket, reports_loss
from relayops.agent.runs import customer_messages
from relayops.agent.state import (
    CardFact,
    ClosedProposal,
    Contact,
    ExtractedFields,
    Facts,
    TicketMessage,
    TransactionFact,
)
from relayops.core.calendar import IST
from relayops.db.tables import (
    accounts,
    action_proposals,
    agent_runs,
    audit_events,
    cards,
    customers,
    disputes,
    escalations,
    intents,
    ticket_messages,
    tickets,
    transactions,
)

MAX_MATCHES = 50  # more than one already means "ask the customer"
IDENTICAL_WITHIN = timedelta(hours=1)  # wide enough to see a third charge; the rule is stricter


def ticket_messages_of(conn: Connection, ticket_id: int) -> list[TicketMessage]:
    rows = conn.execute(
        select(ticket_messages)
        .where(ticket_messages.c.ticket_id == ticket_id)
        .order_by(ticket_messages.c.sent_at, ticket_messages.c.id)
    )
    return [TicketMessage(sender=r.sender, body=r.body, sent_at=r.sent_at) for r in rows]


def find_matches(
    conn: Connection, customer_id: int, fields: ExtractedFields
) -> list[TransactionFact]:
    """The customer's debits, in any of their accounts, that fit every detail given."""
    conditions = [accounts.c.customer_id == customer_id, transactions.c.direction == "debit"]
    if fields.amount_paise is not None:
        conditions.append(transactions.c.amount_paise == fields.amount_paise)
    if fields.rail is not None:
        conditions.append(transactions.c.rail == fields.rail)
    if fields.reference is not None:
        conditions.append(func.upper(transactions.c.reference) == fields.reference.upper())
    if fields.merchant is not None:
        conditions.append(transactions.c.merchant.icontains(fields.merchant, autoescape=True))
    if fields.transfer_date is not None:
        day = datetime.combine(fields.transfer_date, time.min, IST)
        conditions.append(
            and_(
                transactions.c.created_at >= day,
                transactions.c.created_at < day + timedelta(days=1),
            )
        )
    return _debits(conn, conditions)


def find_identical(conn: Connection, match: TransactionFact) -> list[TransactionFact]:
    """Other charges of the same amount at the same shop, close in time."""
    return _debits(
        conn,
        [
            accounts.c.id == match.account_id,
            transactions.c.id != match.transaction_id,
            transactions.c.direction == "debit",
            transactions.c.rail == match.rail,
            transactions.c.merchant == match.merchant,
            transactions.c.amount_paise == match.amount_paise,
            transactions.c.created_at.between(
                match.created_at - IDENTICAL_WITHIN, match.created_at + IDENTICAL_WITHIN
            ),
        ],
    )


def _debits(conn: Connection, conditions: list[ColumnElement[bool]]) -> list[TransactionFact]:
    credit = transactions.alias("credit")
    rows = conn.execute(
        select(transactions, credit.c.id.label("credited_by"))
        .join(accounts, transactions.c.account_id == accounts.c.id)
        .outerjoin(credit, credit.c.reverses_transaction_id == transactions.c.id)
        .where(*conditions)
        .order_by(transactions.c.created_at.desc(), transactions.c.id.desc())
        .limit(MAX_MATCHES)
    )
    return [
        TransactionFact(
            transaction_id=r.id,
            account_id=r.account_id,
            amount_paise=r.amount_paise,
            rail=r.rail,
            status=r.status,
            merchant=r.merchant,
            posted=r.posted_at is not None,
            credited=r.credited_by is not None,
            created_at=r.created_at,
        )
        for r in rows
    ]


def _contact(conn: Connection, ticket_id: int, opened_at: datetime, transaction_id: int) -> Contact:
    earlier = conn.execute(
        select(func.count(), func.min(tickets.c.opened_at)).where(
            tickets.c.transaction_id == transaction_id,
            tickets.c.id != ticket_id,
            tickets.c.opened_at <= opened_at,
        )
    ).one()
    raised_at = conn.execute(
        select(func.min(disputes.c.raised_at)).where(disputes.c.transaction_id == transaction_id)
    ).scalar_one()
    return Contact(
        transaction_id=transaction_id,
        earlier_contacts=earlier[0],
        first_contact_at=earlier[1] or opened_at,
        dispute_raised_at=raised_at,
    )


def loss_reported_since(conn: Connection, ticket_id: int, intent: str) -> bool:
    """Is there any sign of loss now? The words and the escalations are read again, by code."""
    subject = conn.execute(select(tickets.c.subject).where(tickets.c.id == ticket_id)).scalar_one()
    return reports_loss(intent, subject, ticket_messages_of(conn, ticket_id)) or known_loss(
        conn, ticket_id
    )


def customer_wrote_since_proposal(conn: Connection, proposal_id: int | None) -> bool:
    """Has the customer written anything, in any ticket, that the proposal is not based on?

    That includes a message the approver has read: nothing records which ones they had seen.

    The run that made the proposal counted the messages when it started. Another run that waits
    on the same proposal is judged by that count too: its approval is for the older evidence.
    An unknown count is treated as a new message.
    """
    row = conn.execute(
        select(tickets.c.customer_id, audit_events.c.payload)
        .select_from(action_proposals)
        .join(tickets, tickets.c.id == action_proposals.c.ticket_id)
        .outerjoin(
            audit_events,
            and_(
                audit_events.c.run_id == action_proposals.c.run_id,
                audit_events.c.event_type == "run.started",
            ),
        )
        .where(action_proposals.c.id == proposal_id)
    ).one()
    known = (row.payload or {}).get("customer_messages")
    return bool(known != customer_messages(conn, row.customer_id))


OtherTicket = tuple[str | None, str, list[TicketMessage]]  # intent, subject, messages


def open_tickets_besides(conn: Connection, ticket_id: int) -> list[OtherTicket]:
    """The customer's other tickets that are not resolved."""
    other = tickets.alias("other")
    rows = conn.execute(
        select(other.c.id, other.c.subject, intents.c.label)
        .join(tickets, tickets.c.customer_id == other.c.customer_id)
        .outerjoin(intents, intents.c.id == other.c.intent_id)
        .where(tickets.c.id == ticket_id, other.c.id != ticket_id, other.c.status != "resolved")
    ).all()
    return [(r.label, r.subject, ticket_messages_of(conn, r.id)) for r in rows]


def known_loss(conn: Connection, ticket_id: int) -> bool:
    """Was a loss ever suspected for this customer, or does another open ticket report one?

    A suspicion counts on any ticket, this one and resolved ones too. A later run in which the
    model says "no" must not take it back, also when the first run broke off before escalating.
    """
    customer_id = select(tickets.c.customer_id).where(tickets.c.id == ticket_id).scalar_subquery()
    to_fraud_team = exists().where(
        escalations.c.ticket_id == tickets.c.id,
        escalations.c.reason == "suspected_fraud",
        tickets.c.customer_id == customer_id,
    )
    by_a_model = exists().where(
        audit_events.c.run_id == agent_runs.c.id,
        audit_events.c.event_type == "node.understand",
        audit_events.c.payload["fields"]["possible_loss"].as_boolean(),
        agent_runs.c.ticket_id == tickets.c.id,
        tickets.c.customer_id == customer_id,
    )
    if conn.execute(select(or_(to_fraud_team, by_a_model))).scalar_one():
        return True
    return any(loss_in_other_ticket(*t) for t in open_tickets_besides(conn, ticket_id))


def gather_facts(conn: Connection, ticket_id: int, fields: ExtractedFields) -> Facts:
    """Everything the rules need to know that is not in the evidence."""
    ticket = conn.execute(select(tickets).where(tickets.c.id == ticket_id)).one()
    matches = find_matches(conn, ticket.customer_id, fields)
    identical = find_identical(conn, matches[0]) if len(matches) == 1 else []
    debits = [*matches, *identical]
    card_rows = conn.execute(
        select(cards)
        .join(accounts, cards.c.account_id == accounts.c.id)
        .where(accounts.c.customer_id == ticket.customer_id)
        .order_by(cards.c.id)
    ).all()
    closed = conn.execute(
        select(action_proposals).where(
            action_proposals.c.status.in_(("rejected", "expired")),
            or_(
                action_proposals.c.transaction_id.in_([m.transaction_id for m in debits]),
                action_proposals.c.card_id.in_([c.id for c in card_rows]),
            ),
        )
    )
    return Facts(
        kyc_status=conn.execute(
            select(customers.c.kyc_status).where(customers.c.id == ticket.customer_id)
        ).scalar_one(),
        matches=matches,
        identical=identical,
        contacts=[_contact(conn, ticket_id, ticket.opened_at, m.transaction_id) for m in debits],
        cards=[
            CardFact(card_id=c.id, last4=c.last4, status=c.status, blocked_reason=c.blocked_reason)
            for c in card_rows
        ],
        closed_proposals=[
            ClosedProposal(
                action_type=p.action_type,
                transaction_id=p.transaction_id,
                card_id=p.card_id,
                status=p.status,
            )
            for p in closed
        ],
        loss_reported=known_loss(conn, ticket_id),
        other_card_answer=any(
            gave_another_answer(messages)
            for _, _, messages in open_tickets_besides(conn, ticket_id)
        ),
    )


def link_ticket(conn: Connection, ticket_id: int, transaction_id: int) -> None:
    """Record what the ticket is about, so the next ticket can count this contact."""
    conn.execute(
        update(tickets).where(tickets.c.id == ticket_id).values(transaction_id=transaction_id)
    )

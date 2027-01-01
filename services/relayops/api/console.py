"""The ticket queue, one ticket with its customer, assignment, staff and policy text."""

from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Path, Query
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import Engine, Row, select

from relayops.agent.offline_model import OFFLINE_MODEL_ID
from relayops.api.params import Limit, Offset, RowId, RunStatus, TicketStatus
from relayops.api.proposals import TransactionRecord, transaction_record
from relayops.data.intent_workflows import Workflow
from relayops.db import console
from relayops.db.console import (
    PRIORITY_OF,
    Classification,
    PriorityLevel,
    PriorityReason,
    TicketFilter,
    TicketSort,
)
from relayops.db.tables import agent_runs, escalations, ticket_messages
from relayops.mcp_server import reads
from relayops.mcp_server.schemas import MAX_BIGINT, AccountSummary, CardRef

Search = Annotated[str, Query(max_length=100, pattern=r"^[^\x00]*$")]
SourceId = Annotated[str, Path(pattern=r"^[A-Z0-9-]{1,40}$")]
Version = Annotated[int, Path(ge=1, le=10_000)]


class StaffMember(BaseModel):
    """Fictional staff. Choosing one in the console is not a login."""

    id: int
    staff_code: str
    full_name: str
    role: Literal["agent", "supervisor"]


class StaffList(BaseModel):
    staff: list[StaffMember]


class SystemInfo(BaseModel):
    """`policy_now` is the clock of the policy rules and SLA dates, not of proposal expiry."""

    policy_now: AwareDatetime
    policy_clock_fixed: bool
    agent_model_id: str | None
    offline_stand_in: bool
    classifier_loaded: bool


class TicketSummary(BaseModel):
    """`intent` is null while the classifier is uncertain: its guess is never an intent.

    `priority` is null for a resolved ticket. It follows from recorded facts only.
    """

    id: int
    ticket_code: str
    customer_id: int
    customer_code: str
    customer_name: str
    status: TicketStatus
    subject: str
    opened_at: AwareDatetime
    intent: str | None
    workflow: Workflow | None
    intent_confidence: float | None
    classification: Classification
    priority: PriorityLevel | None
    priority_reason: PriorityReason | None
    assigned_to: StaffMember | None
    first_response_due_at: AwareDatetime | None
    resolution_due_at: AwareDatetime | None
    last_run_id: UUID | None
    last_run_status: RunStatus | None


class TicketList(BaseModel):
    tickets: list[TicketSummary]
    total: int


class Message(BaseModel):
    id: int
    sender: Literal["customer", "agent", "staff"]
    body: str
    sent_at: AwareDatetime


class TicketRun(BaseModel):
    run_id: UUID
    status: RunStatus
    failure_reason: str | None
    started_at: AwareDatetime
    finished_at: AwareDatetime | None


class Escalation(BaseModel):
    reason: str
    run_id: UUID
    created_at: AwareDatetime


class TicketDetail(BaseModel):
    ticket: TicketSummary
    messages: list[Message]
    runs: list[TicketRun]
    escalations: list[Escalation]


class OtherTicket(BaseModel):
    id: int
    ticket_code: str
    subject: str
    status: TicketStatus
    opened_at: AwareDatetime


class CustomerContext(BaseModel):
    """The ticket's customer only. Account numbers are masked; contact details are left out."""

    customer_code: str
    full_name: str
    kyc_status: str
    accounts: list[AccountSummary]
    cards: list[CardRef]
    transactions: list[TransactionRecord]
    linked_transaction_id: int | None
    other_tickets: list[OtherTicket]


class AssignmentRequest(BaseModel):
    """`changed_by` comes from the demo staff picker. It is not an authenticated identity."""

    staff_id: Annotated[int, Field(strict=True, ge=1, le=MAX_BIGINT)] | None
    changed_by: Annotated[int, Field(strict=True, ge=1, le=MAX_BIGINT)]


class PolicySection(BaseModel):
    section: str
    text: str


class PolicyDocument(BaseModel):
    source_id: str
    version: int
    title: str
    effective_date: date
    superseded_by_version: int | None
    sections: list[PolicySection]


def _summary(row: Row[Any]) -> TicketSummary:
    assigned = None
    if row.assigned_staff_id is not None:
        assigned = StaffMember(
            id=row.assigned_staff_id,
            staff_code=row.staff_code,
            full_name=row.staff_name,
            role=row.staff_role,
        )
    level = PRIORITY_OF[row.priority_reason] if row.priority_reason else None
    return TicketSummary.model_validate(
        {**row._mapping, "priority": level, "assigned_to": assigned}
    )


def _sections(title: str, chunks: list[tuple[str, str]]) -> list[PolicySection]:
    """Put the pieces of each section back together, without the heading the chunks repeat."""
    texts: dict[str, list[str]] = {}
    for section, content in chunks:
        texts.setdefault(section, []).append(content.removeprefix(f"{title} > {section}\n\n"))
    return [PolicySection(section=s, text="\n\n".join(parts)) for s, parts in texts.items()]


def console_routes(
    app: Engine,
    clock: Callable[[], datetime],
    *,
    clock_fixed: bool,
    model_id: str | None,
    classifier_loaded: bool,
) -> APIRouter:
    """`app` logs in as `relay_app`. `model_id` is None if no agent is configured."""
    router = APIRouter()

    @router.get("/system")
    def system() -> SystemInfo:
        return SystemInfo(
            policy_now=clock(),
            policy_clock_fixed=clock_fixed,
            agent_model_id=model_id,
            offline_stand_in=model_id == OFFLINE_MODEL_ID,
            classifier_loaded=classifier_loaded,
        )

    @router.get("/staff")
    def list_staff() -> StaffList:
        with app.connect() as conn:
            rows = console.staff_members(conn)
        return StaffList(staff=[StaffMember.model_validate(r, from_attributes=True) for r in rows])

    @router.get("/tickets")
    def list_tickets(
        status: TicketStatus | None = None,
        workflow: Workflow | None = None,
        classification: Classification | None = None,
        priority: PriorityLevel | None = None,
        assigned_to: Annotated[int | None, Query(ge=1, le=MAX_BIGINT)] = None,
        unassigned: bool = False,
        q: Search = "",
        sort: TicketSort = "newest",
        limit: Limit = 50,
        offset: Offset = 0,
    ) -> TicketList:
        wanted = TicketFilter(
            status, workflow, classification, priority, assigned_to, unassigned, q.strip()
        )
        with app.connect() as conn:
            rows, total = console.ticket_page(conn, wanted, sort, limit, offset)
        return TicketList(tickets=[_summary(r) for r in rows], total=total)

    @router.get("/tickets/{ticket_id}")
    def get_ticket(ticket_id: RowId) -> TicketDetail:
        with app.connect() as conn:
            ticket = _summary(console.ticket_by_id(conn, ticket_id))
            messages = conn.execute(
                select(ticket_messages)
                .where(ticket_messages.c.ticket_id == ticket_id)
                .order_by(ticket_messages.c.sent_at, ticket_messages.c.id)
            ).all()
            runs = conn.execute(
                select(agent_runs, agent_runs.c.id.label("run_id"))
                .where(agent_runs.c.ticket_id == ticket_id)
                .order_by(agent_runs.c.started_at.desc())
            ).all()
            raised = conn.execute(
                select(escalations)
                .where(escalations.c.ticket_id == ticket_id)
                .order_by(escalations.c.id)
            ).all()
        return TicketDetail(
            ticket=ticket,
            messages=[Message.model_validate(m, from_attributes=True) for m in messages],
            runs=[TicketRun.model_validate(r, from_attributes=True) for r in runs],
            escalations=[Escalation.model_validate(e, from_attributes=True) for e in raised],
        )

    @router.get("/tickets/{ticket_id}/customer")
    def get_customer(ticket_id: RowId) -> CustomerContext:
        """The customer comes from the ticket row, never from the caller."""
        with app.connect() as conn:
            ticket = console.ticket_by_id(conn, ticket_id)
            profile = reads.customer_profile(conn, ticket.customer_id).profile
            if profile is None:
                raise console.UnknownRecord("customer")
            accounts = [
                reads.account_summary(conn, ticket.customer_id, a.account_id).account
                for a in profile.accounts
            ]
            recent = console.recent_transactions(conn, ticket.customer_id)
            others = console.other_tickets(conn, ticket.customer_id, ticket_id)
        return CustomerContext(
            customer_code=profile.customer_code,
            full_name=profile.full_name,
            kyc_status=profile.kyc_status,
            accounts=[a for a in accounts if a is not None],
            cards=profile.cards,
            transactions=[transaction_record(t) for t in recent],
            linked_transaction_id=ticket.transaction_id,
            other_tickets=[OtherTicket.model_validate(t, from_attributes=True) for t in others],
        )

    @router.put("/tickets/{ticket_id}/assignment")
    def assign(ticket_id: RowId, request: AssignmentRequest) -> TicketSummary:
        console.assign_ticket(app, ticket_id, request.staff_id, request.changed_by)
        with app.connect() as conn:
            return _summary(console.ticket_by_id(conn, ticket_id))

    @router.get("/policies/{source_id}/versions/{version}")
    def get_policy(source_id: SourceId, version: Version) -> PolicyDocument:
        with app.connect() as conn:
            document = console.policy_document(conn, source_id, version)
            chunks = [(c.section, c.content) for c in console.policy_chunks(conn, document.id)]
        return PolicyDocument(
            source_id=document.source_id,
            version=document.version,
            title=document.title,
            effective_date=document.effective_date,
            superseded_by_version=document.superseded_by_version,
            sections=_sections(document.title, chunks),
        )

    return router

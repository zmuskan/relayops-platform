"""Committed test customers, for behaviour that spans roles, connections and transactions.

Everything created here is deleted afterwards, so the shared fixture data other tests
compare against stays as loaded. Audit events stay: the table is append-only.
"""

import secrets
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, delete, insert, select, text, update

from relayops.db.tables import (
    accounts,
    action_proposals,
    agent_runs,
    approvals,
    audit_events,
    cards,
    customers,
    disputes,
    escalations,
    staff,
    ticket_messages,
    tickets,
    tool_invocations,
    transactions,
)

NOW = text("now()")


@dataclass(frozen=True)
class Case:
    """One customer with an account, a transaction, a card, a ticket and a running run."""

    customer_id: int
    account_id: int
    transaction_id: int
    card_id: int
    ticket_id: int
    run_id: UUID


@dataclass(frozen=True)
class Scenario:
    """A copied fixture customer. Ids are in the order of the fixture's own."""

    customer_id: int
    ticket_id: int  # the open one
    transaction_ids: list[int]
    card_ids: list[int]


class Bank:
    def __init__(self, owner: Engine) -> None:
        self.owner = owner
        self._customers: list[int] = []

    def _insert(self, table: Any, **values: Any) -> Any:
        with self.owner.begin() as conn:
            return conn.execute(insert(table).values(**values).returning(table.c.id)).scalar_one()

    def case(
        self,
        *,
        kyc: str = "verified",
        account_status: str = "active",
        amount_paise: int = 850_000,
        status: str = "failed",
        direction: str = "debit",
        posted: bool = True,
        card_status: str = "blocked",
        blocked_reason: str | None = "wrong_pin_attempts",
    ) -> Case:
        tag = secrets.token_hex(6)
        customer_id = self._insert(
            customers,
            customer_code=f"CUST-T{tag}",
            full_name="Test Person",
            email=f"{tag}@example.test",
            phone="9000000000",
            kyc_status=kyc,
            created_at=NOW,
        )
        self._customers.append(customer_id)
        account_id = self._insert(
            accounts,
            customer_id=customer_id,
            account_number=f"T{tag}1234",
            account_type="savings",
            status=account_status,
            opening_balance_paise=100_000_000,
            opened_at=NOW,
        )
        transaction_id = self.transaction(
            account_id, amount_paise=amount_paise, status=status, direction=direction, posted=posted
        )
        card_id = self._insert(
            cards,
            account_id=account_id,
            last4="4321",
            status=card_status,
            blocked_reason=blocked_reason,
            issued_at=NOW,
        )
        ticket_id = self.ticket(customer_id)
        return Case(
            customer_id, account_id, transaction_id, card_id, ticket_id, self.run(ticket_id)
        )

    def scenario(self, customer_code: str) -> "Scenario":
        """A committed copy of a fixture customer, so a test may change it."""
        tag = secrets.token_hex(6)
        with self.owner.begin() as conn:
            original = conn.execute(
                select(customers).where(customers.c.customer_code == customer_code)
            ).one()

            def copy(table: Any, condition: Any, **replacements: Any) -> dict[int, int]:
                ids: dict[int, int] = {}
                rows = conn.execute(select(table).where(condition).order_by(table.c.id))
                for row in rows.mappings().all():
                    values = {k: v for k, v in row.items() if k != "id"}
                    for name, new in replacements.items():
                        values[name] = new(row) if callable(new) else new
                    ids[row["id"]] = conn.execute(
                        insert(table).values(**values).returning(table.c.id)
                    ).scalar_one()
                return ids

            customer_id = copy(
                customers,
                customers.c.id == original.id,
                customer_code=f"CUST-T{tag}",
                email=f"{tag}@example.test",
            )[original.id]
            self._customers.append(customer_id)
            account_ids = copy(
                accounts,
                accounts.c.customer_id == original.id,
                customer_id=customer_id,
                account_number=lambda r: f"T{tag}{r['id']}",
            )
            card_ids = copy(
                cards,
                cards.c.account_id.in_(account_ids),
                account_id=lambda r: account_ids[r["account_id"]],
            )
            transaction_ids = copy(
                transactions,
                transactions.c.account_id.in_(account_ids),
                account_id=lambda r: account_ids[r["account_id"]],
                reference=lambda r: f"T{tag}{r['id']}",
            )
            copy(
                disputes,
                disputes.c.transaction_id.in_(transaction_ids),
                transaction_id=lambda r: transaction_ids[r["transaction_id"]],
            )
            ticket_ids = copy(
                tickets,
                tickets.c.customer_id == original.id,
                customer_id=customer_id,
                ticket_code=lambda r: f"T{tag}-{r['id']}",
                transaction_id=lambda r: transaction_ids.get(r["transaction_id"]),
            )
            copy(
                ticket_messages,
                ticket_messages.c.ticket_id.in_(ticket_ids),
                ticket_id=lambda r: ticket_ids[r["ticket_id"]],
            )
            open_ticket = conn.execute(
                select(tickets.c.id).where(
                    tickets.c.customer_id == customer_id, tickets.c.status == "open"
                )
            ).scalar_one()
        return Scenario(
            customer_id, open_ticket, list(transaction_ids.values()), list(card_ids.values())
        )

    def say(self, ticket_id: int, body: str) -> None:
        """Replace what the customer wrote."""
        with self.owner.begin() as conn:
            conn.execute(
                update(ticket_messages)
                .where(ticket_messages.c.ticket_id == ticket_id)
                .values(body=body)
            )

    def transaction(self, account_id: int, **overrides: Any) -> int:
        posted = overrides.pop("posted", True)
        values: dict[str, Any] = {
            "account_id": account_id,
            "direction": "debit",
            "amount_paise": 850_000,
            "rail": "UPI",
            "status": "failed",
            "reference": f"T-{secrets.token_hex(8)}",
            "counterparty": "someone@okrelay",
            "posted_at": NOW if posted else None,
            "created_at": NOW,
            "updated_at": NOW,
        }
        return int(self._insert(transactions, **(values | overrides)))

    def ticket(self, customer_id: int, body: str = "please help") -> int:
        ticket_id = self._insert(
            tickets,
            ticket_code=f"TKT-T{secrets.token_hex(6)}",
            customer_id=customer_id,
            subject="help",
            status="open",
            opened_at=NOW,
        )
        self._insert(
            ticket_messages, ticket_id=ticket_id, sender="customer", body=body, sent_at=NOW
        )
        return int(ticket_id)

    def run(self, ticket_id: int) -> UUID:
        run_id: UUID = self._insert(agent_runs, ticket_id=ticket_id)
        return run_id

    def finish_run(self, run_id: UUID, status: str = "completed") -> None:
        self.set(agent_runs, run_id, status=status, finished_at=NOW)

    def propose(self, case: Case) -> int:
        """A reversal proposal made by the case's run; the trigger fills in the rest."""
        return int(
            self._insert(
                action_proposals,
                run_id=case.run_id,
                ticket_id=case.ticket_id,
                action_type="reversal",
                transaction_id=case.transaction_id,
            )
        )

    def set(self, table: Any, row_id: Any, **values: Any) -> None:
        with self.owner.begin() as conn:
            conn.execute(update(table).where(table.c.id == row_id).values(**values))

    def row(self, table: Any, row_id: Any) -> Any:
        with self.owner.connect() as conn:
            return conn.execute(select(table).where(table.c.id == row_id)).one()

    def staff_id(self, role: str = "agent") -> int:
        with self.owner.connect() as conn:
            query = select(staff.c.id).where(staff.c.role == role).order_by(staff.c.id).limit(1)
            return int(conn.execute(query).scalar_one())

    def credits_for(self, transaction_id: int) -> list[Any]:
        with self.owner.connect() as conn:
            query = select(transactions).where(
                transactions.c.reverses_transaction_id == transaction_id
            )
            return list(conn.execute(query).all())

    def events(self, run_id: UUID) -> list[Any]:
        with self.owner.connect() as conn:
            query = (
                select(audit_events)
                .where(audit_events.c.run_id == run_id)
                .order_by(audit_events.c.id)
            )
            return list(conn.execute(query).all())

    def tamper(self, proposal_id: int, assignment: str) -> None:
        """Change a protected proposal column the way only the owner could: triggers off."""
        with self.owner.begin() as conn:
            conn.execute(text("ALTER TABLE action_proposals DISABLE TRIGGER USER"))
            conn.execute(
                text(f"UPDATE action_proposals SET {assignment} WHERE id = :id"),
                {"id": proposal_id},
            )
            conn.execute(text("ALTER TABLE action_proposals ENABLE TRIGGER USER"))

    def make_overdue(self, proposal_id: int) -> None:
        self.tamper(proposal_id, "expires_at = now() - interval '1 second'")

    def remove_everything(self) -> None:
        with self.owner.begin() as conn:
            own_accounts = select(accounts.c.id).where(accounts.c.customer_id.in_(self._customers))
            own_tickets = select(tickets.c.id).where(tickets.c.customer_id.in_(self._customers))
            own_runs = select(agent_runs.c.id).where(agent_runs.c.ticket_id.in_(own_tickets))
            own_proposals = select(action_proposals.c.id).where(
                action_proposals.c.ticket_id.in_(own_tickets)
            )
            conn.execute(
                update(agent_runs)
                .where(agent_runs.c.ticket_id.in_(own_tickets))
                .values(awaiting_proposal_id=None)
            )
            run_ids = [str(i) for i in conn.execute(own_runs).scalars()]
            for name in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                conn.execute(
                    text(f"DELETE FROM {name} WHERE thread_id = ANY(:runs)"), {"runs": run_ids}
                )
            own_transactions = select(transactions.c.id).where(
                transactions.c.account_id.in_(own_accounts)
            )
            for table, condition in (
                (disputes, disputes.c.transaction_id.in_(own_transactions)),
                (approvals, approvals.c.proposal_id.in_(own_proposals)),
                (action_proposals, action_proposals.c.ticket_id.in_(own_tickets)),
                (escalations, escalations.c.ticket_id.in_(own_tickets)),
                (tool_invocations, tool_invocations.c.run_id.in_(own_runs)),
                (agent_runs, agent_runs.c.ticket_id.in_(own_tickets)),
                (ticket_messages, ticket_messages.c.ticket_id.in_(own_tickets)),
                (tickets, tickets.c.customer_id.in_(self._customers)),
                (cards, cards.c.account_id.in_(own_accounts)),
                (
                    transactions,
                    transactions.c.reverses_transaction_id.is_not(None)
                    & transactions.c.account_id.in_(own_accounts),
                ),
                (transactions, transactions.c.account_id.in_(own_accounts)),
                (accounts, accounts.c.customer_id.in_(self._customers)),
                (customers, customers.c.id.in_(self._customers)),
            ):
                conn.execute(delete(table).where(condition))

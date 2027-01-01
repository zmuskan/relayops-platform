import { Link } from "react-router";

import { describeError } from "../../api/errors";
import { useAssign, useCustomer, useSystem } from "../../api/queries";
import type { CustomerContext, TicketSummary } from "../../api/types";
import { Kyc } from "../../components/Records";
import { Badge, Empty, Facts, Loaded, Panel } from "../../components/ui";
import { day, moment, money } from "../../lib/format";
import { PRIORITY_REASON, TICKET_STATUS, words } from "../../lib/labels";
import { useIdentity } from "../staff/identity";
import { PriorityBadge } from "./TicketsPage";

function Due({ at, now, open }: { at: string | null; now: string | undefined; open: boolean }) {
  if (at === null) return <span className="muted">Set when an investigation starts</span>;
  // The policy clock, not the real one: the demo data lives on a fixed day.
  const overdue = open && now !== undefined && new Date(at) < new Date(now);
  return (
    <>
      {moment(at)} {overdue && <Badge tone="bad">Overdue</Badge>}
    </>
  );
}

function Assignment({ ticket }: { ticket: TicketSummary }) {
  const { staff, current } = useIdentity();
  const assign = useAssign(ticket.id);
  return (
    <div className="field">
      <label htmlFor="assignee">Assigned to</label>
      <select
        id="assignee"
        value={ticket.assigned_to?.id ?? ""}
        disabled={!current || assign.isPending}
        aria-describedby="assignee-help"
        onChange={(event) => {
          if (!current) return;
          const chosen = event.target.value;
          assign.mutate({
            staff_id: chosen === "" ? null : Number(chosen),
            changed_by: current.id,
          });
        }}
      >
        <option value="">Nobody</option>
        {staff.map((s) => (
          <option key={s.id} value={s.id}>
            {s.full_name} ({s.role})
          </option>
        ))}
      </select>
      <p id="assignee-help" className="muted small" role={assign.error ? "alert" : undefined}>
        {assign.error
          ? describeError(assign.error)
          : current
            ? "For information only. It gives no rights."
            : "Choose who you are in the side bar to change this."}
      </p>
    </div>
  );
}

export function TicketFacts({ ticket }: { ticket: TicketSummary }) {
  const system = useSystem();
  const open = ticket.status !== "resolved";
  const now = system.data?.policy_now;
  return (
    <Panel title="Ticket">
      <Assignment ticket={ticket} />
      <Facts
        items={[
          ["Status", TICKET_STATUS[ticket.status].text],
          ["Priority", <PriorityBadge key="p" ticket={ticket} />],
          [
            "Why",
            ticket.priority_reason ? PRIORITY_REASON[ticket.priority_reason] : "Ticket is resolved",
          ],
          ["Opened", moment(ticket.opened_at)],
          [
            "First reply due",
            <Due key="f" at={ticket.first_response_due_at} now={now} open={false} />,
          ],
          ["Resolution due", <Due key="r" at={ticket.resolution_due_at} now={now} open={open} />],
        ]}
      />
    </Panel>
  );
}

function Transactions({ customer }: { customer: CustomerContext }) {
  if (customer.transactions.length === 0) return <Empty>No transactions.</Empty>;
  return (
    <ul className="plain rows">
      {customer.transactions.map((t) => (
        <li
          key={t.transaction_id}
          className={t.transaction_id === customer.linked_transaction_id ? "linked" : undefined}
        >
          <span>
            <strong>
              {t.direction === "credit" ? "+" : "−"}
              {money(t.amount_paise)}
            </strong>{" "}
            {t.merchant ?? t.counterparty}
            {t.transaction_id === customer.linked_transaction_id && (
              <>
                {" "}
                <Badge tone="info">This ticket</Badge>
              </>
            )}
          </span>
          <span className="muted small">
            {day(t.created_at)} · {t.rail} · {words(t.status)}
            {t.reversed_by_transaction_id !== null && " · money returned"}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function CustomerPanels({ ticket }: { ticket: TicketSummary }) {
  const customer = useCustomer(ticket.id, `${ticket.status}-${ticket.last_run_status ?? ""}`);
  return (
    <Loaded query={customer} what="customer">
      {(c) => (
        <>
          <Panel title="Customer" aside={<span className="muted small">Seeded demo data</span>}>
            <Facts
              items={[
                ["Name", c.full_name],
                [
                  "Code",
                  <span key="code" className="code">
                    {c.customer_code}
                  </span>,
                ],
                ["Identity (KYC)", <Kyc key="k" status={c.kyc_status} />],
              ]}
            />
            <h3>Accounts</h3>
            <ul className="plain rows">
              {c.accounts.map((a) => (
                <li key={a.account_id}>
                  <span>
                    {words(a.account_type)} {a.masked_account_number}{" "}
                    <strong>{money(a.balance_paise)}</strong>
                  </span>
                  <span className="muted small">{words(a.status)}</span>
                </li>
              ))}
            </ul>
            <h3>Cards</h3>
            {c.cards.length === 0 && <Empty>No cards.</Empty>}
            <ul className="plain rows">
              {c.cards.map((card) => (
                <li key={card.card_id}>
                  <span>Card ending {card.last4}</span>
                  <span className="muted small">
                    {words(card.status)}
                    {card.blocked_reason && `: ${words(card.blocked_reason).toLowerCase()}`}
                  </span>
                </li>
              ))}
            </ul>
          </Panel>
          <Panel title="Recent transactions">
            <Transactions customer={c} />
          </Panel>
          <Panel title="Other tickets">
            {c.other_tickets.length === 0 && <Empty>No other tickets.</Empty>}
            <ul className="plain rows">
              {c.other_tickets.map((t) => (
                <li key={t.id}>
                  <Link to={`/tickets/${t.id}`}>{t.subject}</Link>
                  <span className="muted small">
                    {day(t.opened_at)} · {TICKET_STATUS[t.status].text}
                  </span>
                </li>
              ))}
            </ul>
          </Panel>
        </>
      )}
    </Loaded>
  );
}

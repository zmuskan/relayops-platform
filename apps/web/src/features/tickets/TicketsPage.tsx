import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useTickets } from "../../api/queries";
import type { TicketSummary } from "../../api/types";
import { Badge, Empty, Loaded, PageHeader, Pager, TableScroll } from "../../components/ui";
import { count, moment, percent } from "../../lib/format";
import { PRIORITY, PRIORITY_REASON, TICKET_STATUS, words, WORKFLOW } from "../../lib/labels";
import { useIdentity } from "../staff/identity";
import { CLASSIFICATION, PAGE_SIZE, SORT, ticketQuery, withParam } from "./params";

const SEARCH_DELAY_MS = 300;

function Choice({
  name,
  label,
  any,
  options,
}: {
  name: string;
  label: string;
  any?: string;
  options: [string, string][];
}) {
  const [params, setParams] = useSearchParams();
  return (
    <div className="field">
      <label htmlFor={`filter-${name}`}>{label}</label>
      <select
        id={`filter-${name}`}
        value={params.get(name) ?? (any === undefined ? options[0]?.[0] : "")}
        onChange={(event) => {
          setParams(withParam(params, name, event.target.value));
        }}
      >
        {any !== undefined && <option value="">{any}</option>}
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </div>
  );
}

function Search() {
  const [params, setParams] = useSearchParams();
  const applied = params.get("q") ?? "";
  const [typed, setTyped] = useState(applied);
  const [seen, setSeen] = useState(applied);
  const [sent, setSent] = useState(applied);
  if (seen !== applied) {
    setSeen(applied);
    // The address changed from outside (Back, or "Clear filters"): show that instead. If it is
    // what this box sent, more may have been typed since.
    if (applied !== sent) setTyped(applied);
    setSent(applied);
  }
  useEffect(() => {
    if (typed.trim() === applied) return;
    const timer = setTimeout(() => {
      setSent(typed.trim());
      setParams((current) => withParam(current, "q", typed.trim()), { replace: true });
    }, SEARCH_DELAY_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [typed, applied, setParams]);
  return (
    <div className="field field-grow">
      <label htmlFor="search">Search</label>
      <input
        id="search"
        type="search"
        maxLength={100}
        placeholder="Ticket, subject, customer name or code"
        value={typed}
        onChange={(event) => {
          setTyped(event.target.value);
        }}
      />
    </div>
  );
}

export function PriorityBadge({ ticket }: { ticket: TicketSummary }) {
  if (!ticket.priority) return <span className="muted">–</span>;
  const { text, tone } = PRIORITY[ticket.priority];
  return <Badge tone={tone}>{text}</Badge>;
}

function Intent({ ticket }: { ticket: TicketSummary }) {
  if (ticket.classification === "unclassified")
    return <span className="muted">Not classified</span>;
  const confidence = ticket.intent_confidence === null ? "" : percent(ticket.intent_confidence, 0);
  if (ticket.classification === "uncertain") {
    return (
      <>
        <Badge tone="wait">Uncertain</Badge>
        <span className="sub">best guess {confidence}, not used</span>
      </>
    );
  }
  return (
    <>
      {ticket.workflow ? WORKFLOW[ticket.workflow] : "–"}
      <span className="sub">
        {words(ticket.intent ?? "")}, {confidence}
      </span>
    </>
  );
}

function TicketTable({ tickets }: { tickets: TicketSummary[] }) {
  return (
    <TableScroll label="Ticket queue">
      <table>
        <thead>
          <tr>
            <th scope="col">Ticket</th>
            <th scope="col">Customer</th>
            <th scope="col">Priority</th>
            <th scope="col">Status</th>
            <th scope="col">Intent</th>
            <th scope="col">Assigned to</th>
            <th scope="col">Opened</th>
          </tr>
        </thead>
        <tbody>
          {tickets.map((t) => (
            <tr key={t.id}>
              <th scope="row">
                <Link to={`/tickets/${t.id}`}>{t.subject}</Link>
                <span className="sub code">{t.ticket_code}</span>
              </th>
              <td>
                {t.customer_name}
                <span className="sub code">{t.customer_code}</span>
              </td>
              <td>
                <PriorityBadge ticket={t} />
                {(t.priority === "high" || t.priority === "medium") && t.priority_reason && (
                  <span className="sub">{PRIORITY_REASON[t.priority_reason]}</span>
                )}
              </td>
              <td>
                <Badge tone={TICKET_STATUS[t.status].tone}>{TICKET_STATUS[t.status].text}</Badge>
              </td>
              <td>
                <Intent ticket={t} />
              </td>
              <td>{t.assigned_to?.full_name ?? <span className="muted">Nobody</span>}</td>
              <td className="nowrap">{moment(t.opened_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

const options = (labels: Record<string, string | { text: string }>): [string, string][] =>
  Object.entries(labels).map(([value, label]) => [
    value,
    typeof label === "string" ? label : label.text,
  ]);

export function TicketsPage() {
  const [params, setParams] = useSearchParams();
  const { staff } = useIdentity();
  const query = ticketQuery(params);
  const tickets = useTickets(query);
  const filtered = [...params.keys()].some((name) => name !== "sort" && name !== "offset");
  return (
    <>
      <PageHeader
        title="Tickets"
        lead="Customers and tickets here are seeded demo data. Nobody in them is real."
      />
      <div className="filters" role="search">
        <Search />
        <Choice name="status" label="Status" any="Any status" options={options(TICKET_STATUS)} />
        <Choice name="priority" label="Priority" any="Any priority" options={options(PRIORITY)} />
        <Choice name="workflow" label="Topic" any="Any topic" options={options(WORKFLOW)} />
        <Choice
          name="classification"
          label="Classification"
          any="Any"
          options={options(CLASSIFICATION)}
        />
        <Choice
          name="assigned"
          label="Assigned to"
          any="Anyone"
          options={[
            ["nobody", "Nobody"],
            ...staff.map((s): [string, string] => [String(s.id), s.full_name]),
          ]}
        />
        <Choice name="sort" label="Order" options={options(SORT)} />
      </div>
      <Loaded query={tickets} what="tickets">
        {({ tickets: rows, total }) => (
          <div aria-busy={tickets.isPlaceholderData}>
            <p className="result-count" role="status">
              {count(total)} {total === 1 ? "ticket" : "tickets"}
              {filtered && (
                <button
                  type="button"
                  className="link"
                  onClick={() => {
                    setParams({});
                  }}
                >
                  Clear filters
                </button>
              )}
            </p>
            {rows.length === 0 ? (
              <Empty>
                {total > 0
                  ? "This page is past the last ticket."
                  : filtered
                    ? "No ticket matches these filters."
                    : "There are no tickets here."}
              </Empty>
            ) : (
              <TicketTable tickets={rows} />
            )}
            <Pager
              total={total}
              offset={query.offset}
              size={PAGE_SIZE}
              onMove={(offset) => {
                setParams(withParam(params, "offset", offset === 0 ? "" : String(offset)));
              }}
            />
          </div>
        )}
      </Loaded>
    </>
  );
}

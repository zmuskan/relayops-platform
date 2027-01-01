import type { ReactNode } from "react";

import type {
  CustomerContext,
  Message,
  ProposalDetail,
  TicketDetail,
  TransactionRecord,
} from "../api/types";
import { moment, money } from "../lib/format";
import { escalationText, words } from "../lib/labels";
import { Empty, Facts } from "./ui";

const SENDER: Record<Message["sender"], string> = {
  customer: "Customer",
  agent: "RelayOps agent",
  staff: "Bank staff",
};

export function Conversation({ messages }: { messages: Message[] }) {
  if (messages.length === 0) return <Empty>This ticket has no messages.</Empty>;
  return (
    <ol className="messages">
      {messages.map((m) => (
        <li key={m.id} className={`message message-${m.sender}`}>
          <p className="message-head">
            <strong>{SENDER[m.sender]}</strong>{" "}
            <time dateTime={m.sent_at}>{moment(m.sent_at)}</time>
          </p>
          <p className="prewrap">{m.body}</p>
        </li>
      ))}
    </ol>
  );
}

export function Escalations({ escalations }: { escalations: TicketDetail["escalations"] }) {
  return (
    <ul className="plain rows">
      {escalations.map((e) => (
        <li key={`${e.run_id}-${e.reason}`}>
          {escalationText(e.reason)}
          <span className="muted small">{moment(e.created_at)}</span>
        </li>
      ))}
    </ul>
  );
}

export function TransactionFacts({ record }: { record: TransactionRecord }) {
  const returned = record.reversed_by_transaction_id;
  const items: [string, ReactNode][] = [
    ["Amount", <strong key="amount">{money(record.amount_paise)}</strong>],
    ["Status", words(record.status)],
    ["Type", `${record.rail} ${record.direction}`],
    ["To", record.merchant ?? record.counterparty],
    [
      "Reference",
      <span key="reference" className="code">
        {record.reference}
      </span>,
    ],
    ["Account", record.masked_account_number],
    ["Made", moment(record.created_at)],
    ["Left the account", record.posted_at ? moment(record.posted_at) : "No"],
    ["Money returned", returned === null ? "No" : `Yes, by transaction ${returned}`],
  ];
  return <Facts items={items} />;
}

export function CardFacts({ card }: { card: NonNullable<ProposalDetail["card"]> }) {
  return (
    <Facts
      items={[
        ["Card", `ending ${card.last4}`],
        ["Status", words(card.status)],
        ["Blocked because", card.blocked_reason ? words(card.blocked_reason) : "–"],
      ]}
    />
  );
}

export function Kyc({ status }: { status: CustomerContext["kyc_status"] }) {
  return status === "verified" ? (
    <>Verified</>
  ) : (
    <strong className="text-bad">Not verified ({status})</strong>
  );
}

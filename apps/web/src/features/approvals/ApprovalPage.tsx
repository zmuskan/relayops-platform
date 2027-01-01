import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import { ApiError, describeError } from "../../api/errors";
import { useDecide, useProposal, useRun, useTicketsById } from "../../api/queries";
import type { Decide, useTicket } from "../../api/queries";
import type { ProposalDetail, TicketDetail, WaitingRun } from "../../api/types";
import {
  CardFacts,
  Conversation,
  Escalations,
  Kyc,
  TransactionFacts,
} from "../../components/Records";
import { Badge, Facts, Loaded, PageHeader, Panel } from "../../components/ui";
import { moment, money } from "../../lib/format";
import { actionText, failureText, PROPOSAL_STATUS, RUN_STATUS } from "../../lib/labels";
import { stepsOf } from "../../lib/timeline";
import { NotFoundPage } from "../NotFoundPage";
import { useIdentity } from "../staff/identity";
import { Finding } from "../tickets/Finding";
import { RetryRun } from "../tickets/RunStatus";
import { parseId } from "../tickets/TicketPage";
import { Expiry } from "./ApprovalsPage";
import { DecisionForm } from "./DecisionForm";

const isActive = (run: WaitingRun) =>
  run.status === "running" || run.status === "awaiting_approval";

function execution({ proposal, runs }: ProposalDetail): ReactNode {
  if (proposal.executed_at) return `Executed ${moment(proposal.executed_at)}`;
  if (proposal.status !== "approved") return "Not executed";
  if (runs.some(isActive)) return <strong>Not executed yet</strong>;
  // For example, the customer reported a loss after the proposal was made.
  return <strong>Held back: the run ended without executing it. Its timeline says why.</strong>;
}

/** Three separate facts: what was decided, whether it was carried out, and what is stuck. */
function Outcome({ detail, attempt }: { detail: ProposalDetail; attempt: Decide }) {
  const { staff } = useIdentity();
  const { proposal, decision, runs } = detail;
  const decider = staff.find((s) => s.id === decision?.staff_id)?.full_name;
  const focus = useRef<HTMLDivElement>(null);
  const attempted = attempt.isSuccess || attempt.isError;
  useEffect(() => {
    // The form this person used is gone: take them to what replaced it.
    if (attempted) focus.current?.focus();
  }, [attempted]);
  return (
    <div ref={focus} tabIndex={-1}>
      {attempt.error instanceof ApiError && !attempt.error.outcomeUnknown && (
        <div className="notice notice-bad" role="alert">
          <span>Your own decision was not recorded. {describeError(attempt.error)}</span>
        </div>
      )}
      <Facts
        items={[
          [
            "Decision",
            decision
              ? `${decision.decision === "approve" ? "Approved" : "Rejected"} by ${decider ?? `staff member ${decision.staff_id}`}, ${moment(decision.decided_at)}`
              : "Nobody decided in time",
          ],
          ["Note", decision?.note ? <q key="n">{decision.note}</q> : "–"],
          ["Execution", execution(detail)],
        ]}
      />
      {runs.map((run) => (
        <div key={run.run_id} className="run-line">
          <p>
            <Link to={`/tickets/${run.ticket_id}?run=${run.run_id}`}>Run</Link>{" "}
            <Badge tone={RUN_STATUS[run.status].tone}>{RUN_STATUS[run.status].text}</Badge>{" "}
            {run.failure_reason !== null && <strong>{failureText(run.failure_reason)}.</strong>}
          </p>
          <RetryRun run={run} proposal={proposal.status} />
        </div>
      ))}
    </div>
  );
}

/** A second ticket about the same record waits on the same proposal: its words count too. */
function TicketEvidence({
  id,
  ticket,
  several,
}: {
  id: number;
  ticket: ReturnType<typeof useTicket>;
  several: boolean;
}) {
  const code = several && ticket.data ? ` in ${ticket.data.ticket.ticket_code}` : "";
  return (
    <Panel
      title={`What the customer wrote${code}`}
      aside={<Link to={`/tickets/${id}`}>Open the ticket</Link>}
    >
      <Loaded query={ticket} what="ticket">
        {({ messages, escalations }) => (
          <>
            <Conversation messages={messages} />
            {escalations.length > 0 && (
              <>
                <h3>Escalated for</h3>
                <Escalations escalations={escalations} />
              </>
            )}
          </>
        )}
      </Loaded>
    </Panel>
  );
}

/**
 * Changes when a ticket, a message or an escalation is added, or when the record's state does.
 * Null while anything is missing.
 */
function evidenceKey(
  { kyc_status, transaction, card }: ProposalDetail,
  tickets: (TicketDetail | undefined)[],
): string | null {
  const parts = tickets.map(
    (t) =>
      t && [
        t.ticket.id,
        t.messages.map((m) => m.id),
        t.escalations.map((e) => [e.run_id, e.reason]),
      ],
  );
  if (parts.includes(undefined)) return null;
  return JSON.stringify([kyc_status, transaction?.status, card?.status, parts]);
}

function Approval({ detail, reload }: { detail: ProposalDetail; reload: () => Promise<boolean> }) {
  const { proposal, transaction, card, runs } = detail;
  const { text, tone } = PROPOSAL_STATUS[proposal.status];
  const pending = proposal.status === "pending_approval";
  const ticketIds = [...new Set([proposal.ticket_id, ...runs.map((r) => r.ticket_id)])];
  const tickets = useTicketsById(ticketIds);
  const run = useRun(proposal.run_id);
  const decide = useDecide(proposal.id);
  return (
    <>
      <p className="crumb">
        <Link to="/approvals">Approvals</Link> / Proposal {proposal.id}
      </p>
      <PageHeader
        title={actionText(proposal.action_type)}
        lead={
          <>
            {proposal.amount_paise !== null && <strong>{money(proposal.amount_paise)} </strong>}
            for {proposal.customer_name} <Badge tone={tone}>{text}</Badge>
          </>
        }
      />
      <div className="workspace">
        <div className="workspace-main">
          {ticketIds.map((id, index) => {
            const ticket = tickets[index];
            return (
              ticket && (
                <TicketEvidence key={id} id={id} ticket={ticket} several={ticketIds.length > 1} />
              )
            );
          })}
          <Panel
            title="Why the agent proposes this"
            aside={
              <Link to={`/tickets/${proposal.ticket_id}?run=${proposal.run_id}`}>
                Full timeline
              </Link>
            }
          >
            <Loaded query={run} what="investigation">
              {({ timeline }) => <Finding steps={stepsOf(timeline)} />}
            </Loaded>
          </Panel>
        </div>
        <aside className="workspace-aside" aria-label="Record and decision">
          <Panel title={transaction ? "Transaction on record" : "Card on record"}>
            {transaction && <TransactionFacts record={transaction} />}
            {card && <CardFacts card={card} />}
            <p className="muted small">Read from the bank&apos;s database, not from the ticket.</p>
          </Panel>
          <Panel title="Customer and time">
            <Facts
              items={[
                ["Customer", `${proposal.customer_name} (${proposal.customer_code})`],
                ["Identity (KYC)", <Kyc key="k" status={detail.kyc_status} />],
                ["Proposed", moment(proposal.created_at)],
                ["Expires", <Expiry key="x" proposal={proposal} />],
              ]}
            />
          </Panel>
          <Panel title={pending ? "Your decision" : "Decision and execution"}>
            {pending ? (
              <DecisionForm
                proposal={proposal}
                evidence={
                  run.data
                    ? evidenceKey(
                        detail,
                        tickets.map((t) => t.data),
                      )
                    : null
                }
                decide={decide}
                reload={reload}
              />
            ) : (
              <Outcome detail={detail} attempt={decide} />
            )}
          </Panel>
        </aside>
      </div>
    </>
  );
}

export function ApprovalPage() {
  const id = parseId(useParams().id);
  return id === undefined ? <NotFoundPage /> : <ApprovalById key={id} id={id} />;
}

function ApprovalById({ id }: { id: number }) {
  const proposal = useProposal(id);
  return (
    <Loaded query={proposal} what="proposal">
      {(detail) => (
        <Approval detail={detail} reload={async () => (await proposal.refetch()).isSuccess} />
      )}
    </Loaded>
  );
}

import { Link, useParams } from "react-router";

import { useProposal, useRun, useTicket } from "../../api/queries";
import type { Proposal, ProposalDetail } from "../../api/types";
import { CardFacts, Conversation, Kyc, TransactionFacts } from "../../components/Records";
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

/** Three separate facts: what was decided, whether it was carried out, and what is stuck. */
function Outcome({ detail }: { detail: ProposalDetail }) {
  const { staff } = useIdentity();
  const { proposal, decision, runs } = detail;
  const decider = staff.find((s) => s.id === decision?.staff_id)?.full_name;
  return (
    <>
      <Facts
        items={[
          [
            "Decision",
            decision
              ? `${decision.decision === "approve" ? "Approved" : "Rejected"} by ${decider ?? `staff member ${decision.staff_id}`}, ${moment(decision.decided_at)}`
              : "Nobody decided in time",
          ],
          ["Note", decision?.note ? <q key="n">{decision.note}</q> : "–"],
          [
            "Execution",
            proposal.executed_at ? (
              `Executed ${moment(proposal.executed_at)}`
            ) : proposal.status === "approved" ? (
              <strong key="e">Not executed yet</strong>
            ) : (
              "Not executed"
            ),
          ],
        ]}
      />
      {runs.map((run) => (
        <div key={run.run_id} className="run-line">
          <p>
            Run <Badge tone={RUN_STATUS[run.status].tone}>{RUN_STATUS[run.status].text}</Badge>{" "}
            {run.failure_reason !== null && <strong>{failureText(run.failure_reason)}.</strong>}
          </p>
          <RetryRun run={run} proposal={proposal.status} />
        </div>
      ))}
    </>
  );
}

function Evidence({
  proposal,
  ticket,
  run,
}: {
  proposal: Proposal;
  ticket: ReturnType<typeof useTicket>;
  run: ReturnType<typeof useRun>;
}) {
  return (
    <>
      <Panel
        title="What the customer wrote"
        aside={<Link to={`/tickets/${proposal.ticket_id}`}>Open the ticket</Link>}
      >
        <Loaded query={ticket} what="ticket">
          {({ messages }) => <Conversation messages={messages} />}
        </Loaded>
      </Panel>
      <Panel
        title="Why the agent proposes this"
        aside={
          <Link to={`/tickets/${proposal.ticket_id}?run=${proposal.run_id}`}>Full timeline</Link>
        }
      >
        <Loaded query={run} what="investigation">
          {({ timeline }) => <Finding steps={stepsOf(timeline)} />}
        </Loaded>
      </Panel>
    </>
  );
}

function Approval({ detail, reload }: { detail: ProposalDetail; reload: () => Promise<boolean> }) {
  const { proposal, transaction, card } = detail;
  const { text, tone } = PROPOSAL_STATUS[proposal.status];
  const pending = proposal.status === "pending_approval";
  const ticket = useTicket(proposal.ticket_id);
  const run = useRun(proposal.run_id);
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
          <Evidence proposal={proposal} ticket={ticket} run={run} />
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
                evidenceShown={ticket.data !== undefined && run.data !== undefined}
                reload={reload}
              />
            ) : (
              <Outcome detail={detail} />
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

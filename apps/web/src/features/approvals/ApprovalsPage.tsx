import { Link, useSearchParams } from "react-router";

import { useProposals } from "../../api/queries";
import type { Proposal } from "../../api/types";
import { Badge, Empty, Loaded, PageHeader, Pager, TableScroll } from "../../components/ui";
import { moment, money, timeLeft } from "../../lib/format";
import { actionText, PROPOSAL_STATUS } from "../../lib/labels";
import { useNow } from "../../lib/useNow";
import { offsetOf, withParam } from "../tickets/params";

const PAGE_SIZE = 25;

/** Real time, not the policy clock: the database ends proposals by its own clock. */
export function Expiry({ proposal }: { proposal: Proposal }) {
  const left = timeLeft(proposal.expires_at, useNow());
  if (proposal.status !== "pending_approval" && proposal.status !== "approved") {
    return <>{moment(proposal.expires_at)}</>;
  }
  return left === null ? <Badge tone="bad">Overdue</Badge> : <>in {left}</>;
}

function ProposalTable({ proposals, past }: { proposals: Proposal[]; past: boolean }) {
  return (
    <TableScroll label="Proposals">
      <table>
        <thead>
          <tr>
            <th scope="col">Action</th>
            <th scope="col" className="number">
              Amount
            </th>
            <th scope="col">Customer</th>
            <th scope="col">Ticket</th>
            <th scope="col">Status</th>
            <th scope="col">Proposed</th>
            {past && <th scope="col">Decided</th>}
            <th scope="col">{past ? "Executed" : "Expires"}</th>
          </tr>
        </thead>
        <tbody>
          {proposals.map((p) => (
            <tr key={p.id}>
              <th scope="row">
                <Link to={`/approvals/${p.id}`}>{actionText(p.action_type)}</Link>
                <span className="sub">Proposal {p.id}</span>
              </th>
              <td className="number">{p.amount_paise === null ? "–" : money(p.amount_paise)}</td>
              <td>
                {p.customer_name}
                <span className="sub code">{p.customer_code}</span>
              </td>
              <td>
                <Link to={`/tickets/${p.ticket_id}`} className="code">
                  {p.ticket_code}
                </Link>
              </td>
              <td>
                <Badge tone={PROPOSAL_STATUS[p.status].tone}>
                  {PROPOSAL_STATUS[p.status].text}
                </Badge>
                {!past && p.needs_supervisor && <span className="sub">Needs a supervisor</span>}
              </td>
              <td className="nowrap">{moment(p.created_at)}</td>
              {past && (
                <td>
                  {p.decided_at ? (
                    <>
                      {moment(p.decided_at)}
                      <span className="sub">by {p.decided_by}</span>
                    </>
                  ) : (
                    "Nobody in time"
                  )}
                </td>
              )}
              <td className="nowrap">
                {past ? p.executed_at ? moment(p.executed_at) : "–" : <Expiry proposal={p} />}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

export function ApprovalsPage() {
  const [params, setParams] = useSearchParams();
  const past = params.get("view") === "history";
  const offset = offsetOf(params);
  const proposals = useProposals({
    status: past ? "decided" : "pending_approval",
    limit: PAGE_SIZE,
    offset,
  });
  return (
    <>
      <PageHeader
        title="Approvals"
        lead="The agent can only propose. Nothing here happens until a person approves it."
      />
      <nav className="tabs" aria-label="Proposals">
        <Link to="/approvals" aria-current={past ? undefined : "page"}>
          Needs a decision
        </Link>
        <Link to="/approvals?view=history" aria-current={past ? "page" : undefined}>
          History
        </Link>
      </nav>
      <Loaded query={proposals} what="proposals">
        {({ proposals: rows, total }) => (
          <div aria-busy={proposals.isPlaceholderData}>
            {rows.length === 0 ? (
              <Empty>
                {past
                  ? "No proposal has been decided yet."
                  : "No proposal is waiting for a decision."}
              </Empty>
            ) : (
              <ProposalTable proposals={rows} past={past} />
            )}
            <Pager
              total={total}
              offset={offset}
              size={PAGE_SIZE}
              onMove={(next) => {
                setParams(withParam(params, "offset", next === 0 ? "" : String(next)));
              }}
            />
          </div>
        )}
      </Loaded>
    </>
  );
}

import { Link } from "react-router";

import { describeError } from "../../api/errors";
import { useProposal, useResumeRun } from "../../api/queries";
import type { ProposalStatus, RunDetail } from "../../api/types";
import { Badge } from "../../components/ui";
import { failureText, PROPOSAL_STATUS, RUN_STATUS } from "../../lib/labels";

/**
 * Continues a run whose proposal was decided but which stopped before it finished. It gives no
 * approval: the database checks the recorded one again.
 */
export function RetryRun({
  run,
  proposal,
}: {
  run: { run_id: string; status: string };
  proposal: ProposalStatus;
}) {
  const resume = useResumeRun();
  if (run.status !== "awaiting_approval" || proposal === "pending_approval") return null;
  return (
    <div className="retry">
      <p>
        The decision is recorded, but the run has not finished. Retrying continues it. It cannot
        approve anything, and nothing is executed twice.
      </p>
      <button
        type="button"
        disabled={resume.isPending}
        onClick={() => {
          resume.mutate(run.run_id);
        }}
      >
        {resume.isPending ? "Retrying…" : "Retry the run"}
      </button>
      {resume.error && <p role="alert">{describeError(resume.error)}</p>}
    </div>
  );
}

export function RunBanner({ run }: { run: RunDetail }) {
  const proposal = useProposal(run.proposal_id ?? undefined);
  const status = proposal.data?.proposal.status;
  const { text, tone } = RUN_STATUS[run.status];
  return (
    <div className={`run-banner run-banner-${tone}`}>
      <p>
        <Badge tone={tone}>{text}</Badge>{" "}
        {run.failure_reason !== null && <strong>{failureText(run.failure_reason)}. </strong>}
        {run.status === "failed" && "Nothing was proposed or executed by this run."}
        {run.proposal_id !== null && (
          <>
            <Link to={`/approvals/${run.proposal_id}`}>Proposal {run.proposal_id}</Link>
            {status && `: ${PROPOSAL_STATUS[status].text.toLowerCase()}`}
          </>
        )}
      </p>
      {status && <RetryRun run={run} proposal={status} />}
    </div>
  );
}

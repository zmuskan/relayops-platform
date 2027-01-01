import { Link, useParams, useSearchParams } from "react-router";

import { describeError } from "../../api/errors";
import { useRun, useStartRun, useSystem, useTicket } from "../../api/queries";
import type { RunDetail, TicketDetail } from "../../api/types";
import { PolicyList } from "../../components/Policy";
import { Conversation } from "../../components/Records";
import { Badge, Empty, Loaded, PageHeader, Panel } from "../../components/ui";
import { count, dollars, moment } from "../../lib/format";
import { escalationText, RUN_STATUS, TICKET_STATUS } from "../../lib/labels";
import { stepsOf } from "../../lib/timeline";
import { NotFoundPage } from "../NotFoundPage";
import { Finding } from "./Finding";
import { RunBanner } from "./RunStatus";
import { CustomerPanels, TicketFacts } from "./TicketAside";
import { Timeline } from "./Timeline";

export function parseId(text: string | undefined): number | undefined {
  return text !== undefined && /^[1-9]\d{0,14}$/.test(text) ? Number(text) : undefined;
}

function StartRun({ detail }: { detail: TicketDetail }) {
  const start = useStartRun(detail.ticket.id);
  const [, setParams] = useSearchParams();
  const system = useSystem();
  const active = detail.runs.some(
    (r) => r.status === "running" || r.status === "awaiting_approval",
  );
  const off = system.data !== undefined && system.data.agent_model_id === null;
  return (
    <div className="start-run">
      <button
        type="button"
        className="primary"
        disabled={active || off || start.isPending}
        onClick={() => {
          // Show the new run, not an older one that was selected.
          start.mutate(undefined, {
            onSuccess: () => {
              setParams({});
            },
          });
        }}
      >
        {start.isPending
          ? "Starting…"
          : detail.runs.length > 0
            ? "Investigate again"
            : "Start investigation"}
      </button>
      {active && <p className="muted small">A run is already in progress.</p>}
      {off && <p className="muted small">The agent is switched off on this server.</p>}
      {start.error && <p role="alert">{describeError(start.error)}</p>}
    </div>
  );
}

function usageText(run: RunDetail): string {
  const tokens = run.input_tokens + run.output_tokens;
  if (tokens === 0) return "no tokens used";
  const cost = run.cost_known ? dollars(run.cost_usd_micros) : "cost unknown, no price configured";
  return `${count(tokens)} tokens, ${cost}`;
}

function RunView({ run }: { run: RunDetail }) {
  const steps = stepsOf(run.timeline);
  return (
    <>
      <RunBanner run={run} />
      <Panel title="Finding">
        <Finding steps={steps} />
      </Panel>
      <Panel title="Reply to the customer">
        {run.response === null ? (
          <Empty>This run has not sent a final reply.</Empty>
        ) : (
          <>
            <p className="prewrap reply">{run.response}</p>
            {run.citations.length > 0 && (
              <>
                <h3>Sources</h3>
                <PolicyList citations={run.citations} />
              </>
            )}
          </>
        )}
      </Panel>
      <Panel
        title="Timeline"
        aside={
          <span className="muted small">
            {run.model_id ?? "No model"} · {usageText(run)}
          </span>
        }
      >
        <Timeline steps={steps} status={run.status} />
      </Panel>
    </>
  );
}

function RunPicker({ detail, selected }: { detail: TicketDetail; selected: string }) {
  const [, setParams] = useSearchParams();
  if (detail.runs.length < 2) return null;
  return (
    <div className="field">
      <label htmlFor="run">Run</label>
      <select
        id="run"
        value={selected}
        onChange={(event) => {
          setParams(
            event.target.value === detail.runs[0]?.run_id ? {} : { run: event.target.value },
          );
        }}
      >
        {detail.runs.map((r, index) => (
          <option key={r.run_id} value={r.run_id}>
            {moment(r.started_at)}, {RUN_STATUS[r.status].text}
            {index === 0 ? " (latest)" : ""}
          </option>
        ))}
      </select>
    </div>
  );
}

function Workspace({ detail }: { detail: TicketDetail }) {
  const { ticket, runs } = detail;
  const [params] = useSearchParams();
  const wanted = params.get("run");
  // Only a run of this ticket: an address must not show another ticket's run here.
  const runId = runs.find((r) => r.run_id === wanted)?.run_id ?? runs[0]?.run_id;
  const run = useRun(runId);
  return (
    <>
      <p className="crumb">
        <Link to="/tickets">Tickets</Link> / <span className="code">{ticket.ticket_code}</span>
      </p>
      <PageHeader
        title={ticket.subject}
        lead={
          <>
            {ticket.customer_name}{" "}
            <Badge tone={TICKET_STATUS[ticket.status].tone}>
              {TICKET_STATUS[ticket.status].text}
            </Badge>
          </>
        }
        actions={<StartRun detail={detail} />}
      />
      <div className="workspace">
        <div className="workspace-main">
          <Panel title="Conversation">
            <Conversation messages={detail.messages} />
          </Panel>
          {runId === undefined ? (
            <Panel title="Investigation">
              <Empty>
                Nobody has investigated this ticket yet. Starting an investigation reads records
                only; anything that changes money or a card needs an approval.
              </Empty>
            </Panel>
          ) : (
            <>
              <RunPicker detail={detail} selected={runId} />
              <Loaded query={run} what="investigation">
                {(loaded) => <RunView run={loaded} />}
              </Loaded>
            </>
          )}
        </div>
        <aside className="workspace-aside" aria-label="Ticket and customer">
          <TicketFacts ticket={ticket} />
          {detail.escalations.length > 0 && (
            <Panel title="Escalations">
              <ul className="plain rows">
                {detail.escalations.map((e) => (
                  <li key={`${e.run_id}-${e.reason}`}>
                    {escalationText(e.reason)}
                    <span className="muted small">{moment(e.created_at)}</span>
                  </li>
                ))}
              </ul>
            </Panel>
          )}
          <CustomerPanels ticket={ticket} />
        </aside>
      </div>
    </>
  );
}

export function TicketPage() {
  const id = parseId(useParams().id);
  return id === undefined ? <NotFoundPage /> : <TicketById key={id} id={id} />;
}

function TicketById({ id }: { id: number }) {
  const ticket = useTicket(id);
  return (
    <Loaded query={ticket} what="ticket">
      {(detail) => <Workspace detail={detail} />}
    </Loaded>
  );
}

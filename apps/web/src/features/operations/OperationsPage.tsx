import { useMemo } from "react";
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import { useRuns, useSummary } from "../../api/queries";
import type { RunQuery } from "../../api/queries";
import type { OperationsSummary, RunListItem, RunStatus, Timing } from "../../api/types";
import { Badge, Empty, Loaded, PageHeader, Pager, Panel, TableScroll } from "../../components/ui";
import { count, day, dollars, duration, moment } from "../../lib/format";
import { escalationText, failureText, PROPOSAL_STATUS, RUN_STATUS, words } from "../../lib/labels";
import { offsetOf, withParam } from "../tickets/params";

const PAGE_SIZE = 20;
const WINDOWS: Record<string, { text: string; hours: number | null }> = {
  all: { text: "All recorded runs", hours: null },
  "24h": { text: "Last 24 hours", hours: 24 },
  "7d": { text: "Last 7 days", hours: 24 * 7 },
  "30d": { text: "Last 30 days", hours: 24 * 30 },
};

function Tile({ name, value, note }: { name: string; value: ReactNode; note?: string }) {
  return (
    <div className="tile">
      <dt>{name}</dt>
      <dd>
        {value}
        {note !== undefined && <span className="sub">{note}</span>}
      </dd>
    </div>
  );
}

const samples = ({ samples: n }: Timing): string =>
  n === 0 ? "nothing measured" : `median of ${count(n)}`;

/** One measure, one hue; every bar carries its own number, so the list reads as a table too. */
function Bars({ items, unit }: { items: [string, number][]; unit: string }) {
  const most = Math.max(1, ...items.map(([, value]) => value));
  return (
    <ul className="bars">
      {items.map(([name, value]) => (
        <li key={name} title={`${name}: ${count(value)} ${unit}`}>
          <span className="bar-name">{name}</span>
          <span className="bar-track" aria-hidden="true">
            <span className="bar" style={{ width: `${(value / most) * 100}%` }} />
          </span>
          <span className="bar-value">{count(value)}</span>
        </li>
      ))}
    </ul>
  );
}

const ranked = (counts: Record<string, number>, name: (code: string) => string) =>
  Object.entries(counts)
    .sort(([, a], [, b]) => b - a)
    .map(([code, value]): [string, number] => [name(code), value]);

function Breakdown({
  title,
  items,
  unit,
  none,
}: {
  title: string;
  items: [string, number][];
  unit: string;
  none: string;
}) {
  return (
    <Panel title={title}>
      {items.length === 0 ? <Empty>{none}</Empty> : <Bars items={items} unit={unit} />}
    </Panel>
  );
}

const label =
  <T extends string>(table: Record<T, { text: string }>) =>
  (code: string) =>
    Object.hasOwn(table, code) ? table[code as T].text : words(code);

function Tools({ summary }: { summary: OperationsSummary }) {
  return (
    <Panel title="Tool calls">
      {summary.tools.length === 0 ? (
        <Empty>No tool was called.</Empty>
      ) : (
        <TableScroll label="Tool calls">
          <table>
            <thead>
              <tr>
                <th scope="col">Tool</th>
                <th scope="col" className="number">
                  Calls
                </th>
                <th scope="col" className="number">
                  Refused
                </th>
                <th scope="col" className="number">
                  Failed
                </th>
                <th scope="col" className="number">
                  Median
                </th>
                <th scope="col" className="number">
                  95th percentile
                </th>
              </tr>
            </thead>
            <tbody>
              {summary.tools.map((t) => (
                <tr key={t.tool}>
                  <th scope="row" className="code">
                    {t.tool}
                  </th>
                  <td className="number">{count(t.calls)}</td>
                  <td className="number">{count(t.refused)}</td>
                  <td className="number">{count(t.failed)}</td>
                  <td className="number">{duration(t.duration.p50_ms)}</td>
                  <td className="number">{duration(t.duration.p95_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </Panel>
  );
}

function Steps({ summary }: { summary: OperationsSummary }) {
  return (
    <Panel title="Steps">
      {summary.steps.length === 0 ? (
        <Empty>No step was recorded.</Empty>
      ) : (
        <TableScroll label="Steps">
          <table>
            <thead>
              <tr>
                <th scope="col">Step</th>
                <th scope="col" className="number">
                  Times run
                </th>
                <th scope="col" className="number">
                  Failed
                </th>
                <th scope="col" className="number">
                  Median
                </th>
                <th scope="col" className="number">
                  95th percentile
                </th>
              </tr>
            </thead>
            <tbody>
              {summary.steps.map((s) => (
                <tr key={s.step}>
                  <th scope="row">{words(s.step)}</th>
                  <td className="number">{count(s.finished)}</td>
                  <td className="number">{count(s.failed)}</td>
                  <td className="number">{duration(s.duration.p50_ms)}</td>
                  <td className="number">{duration(s.duration.p95_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </Panel>
  );
}

function costText(row: {
  offline_stand_in: boolean;
  tokens: number;
  known: boolean;
  cost: number;
}) {
  if (row.offline_stand_in) return "No language model used";
  if (row.tokens === 0) return "No tokens used";
  return row.known ? dollars(row.cost) : "Unknown, no price set";
}

function Models({ summary }: { summary: OperationsSummary }) {
  return (
    <Panel title="Models, tokens and estimated cost">
      {summary.models.length === 0 ? (
        <Empty>No run was recorded.</Empty>
      ) : (
        <TableScroll label="Models">
          <table>
            <thead>
              <tr>
                <th scope="col">Model</th>
                <th scope="col" className="number">
                  Runs
                </th>
                <th scope="col" className="number">
                  Tokens in
                </th>
                <th scope="col" className="number">
                  Tokens out
                </th>
                <th scope="col" className="number">
                  Estimated cost
                </th>
              </tr>
            </thead>
            <tbody>
              {summary.models.map((m) => (
                <tr key={m.model_id ?? "none"}>
                  <th scope="row">
                    <span className="code">{m.model_id ?? "not recorded"}</span>
                    {m.offline_stand_in && <span className="sub">fixed rules, for demos</span>}
                  </th>
                  <td className="number">{count(m.runs)}</td>
                  <td className="number">{count(m.input_tokens)}</td>
                  <td className="number">{count(m.output_tokens)}</td>
                  <td className="number">
                    {costText({
                      offline_stand_in: m.offline_stand_in,
                      tokens: m.input_tokens + m.output_tokens,
                      known: m.unpriced_runs < m.runs,
                      cost: m.cost_usd_micros,
                    })}
                    {m.unpriced_runs > 0 && m.unpriced_runs < m.runs && (
                      <span className="sub">without {count(m.unpriced_runs)} unpriced runs</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </Panel>
  );
}

function Totals({ summary }: { summary: OperationsSummary }) {
  const by = summary.runs_by_status;
  return (
    <>
      <dl className="tiles">
        <Tile name="Runs" value={count(summary.total_runs)} />
        <Tile name="Completed" value={count(by.completed ?? 0)} />
        <Tile name="Escalated" value={count(by.escalated ?? 0)} />
        <Tile name="Awaiting approval" value={count(by.awaiting_approval ?? 0)} />
        <Tile name="Failed" value={count(by.failed ?? 0)} />
        <Tile
          name="Working time per run"
          value={duration(summary.step_time.p50_ms)}
          note={samples(summary.step_time)}
        />
        <Tile
          name="Wait for a decision"
          value={duration(summary.decision_wait.p50_ms)}
          note={samples(summary.decision_wait)}
        />
      </dl>
      <p className="muted small">
        Working time adds up the recorded steps of a run. It leaves out the wait for a decision and
        the start of the tool server.
      </p>
      <div className="columns">
        <Breakdown
          title="Runs by day"
          items={summary.runs_by_day.map((d) => [day(d.day), d.runs])}
          unit="runs"
          none="No run was recorded."
        />
        <Breakdown
          title="Proposals"
          items={ranked(summary.proposals_by_status, label(PROPOSAL_STATUS))}
          unit="proposals"
          none="Nothing was proposed."
        />
        <Breakdown
          title="Escalations by reason"
          items={ranked(summary.escalations_by_reason, escalationText)}
          unit="escalations"
          none="Nothing was escalated."
        />
        <Breakdown
          title="Runs that stopped on an error"
          items={ranked(summary.runs_by_failure, failureText)}
          unit="runs"
          none="No run stopped on an error."
        />
      </div>
      <Tools summary={summary} />
      <Steps summary={summary} />
      <Models summary={summary} />
    </>
  );
}

function RunTable({ runs }: { runs: RunListItem[] }) {
  return (
    <TableScroll label="Run history">
      <table>
        <thead>
          <tr>
            <th scope="col">Started</th>
            <th scope="col">Ticket</th>
            <th scope="col">Outcome</th>
            <th scope="col">Proposal</th>
            <th scope="col">Escalated for</th>
            <th scope="col" className="number">
              Tool calls
            </th>
            <th scope="col" className="number">
              Working time
            </th>
            <th scope="col">Tokens and cost</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.run_id}>
              <th scope="row" className="nowrap">
                <Link to={`/tickets/${r.ticket_id}?run=${r.run_id}`}>{moment(r.started_at)}</Link>
              </th>
              <td className="code">{r.ticket_code}</td>
              <td>
                <Badge tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].text}</Badge>
                {r.failure_reason !== null && (
                  <span className="sub">{failureText(r.failure_reason)}</span>
                )}
              </td>
              <td>
                {r.proposal_id === null ? (
                  "–"
                ) : (
                  <>
                    <Link to={`/approvals/${r.proposal_id}`}>Proposal {r.proposal_id}</Link>
                    {r.proposal_status && (
                      <span className="sub">{PROPOSAL_STATUS[r.proposal_status].text}</span>
                    )}
                  </>
                )}
              </td>
              <td className="wide">
                {r.escalation_reasons.length === 0
                  ? "–"
                  : r.escalation_reasons.map(escalationText).join("; ")}
              </td>
              <td className="number">{count(r.tool_calls)}</td>
              <td className="number">{duration(r.step_ms)}</td>
              <td>
                {costText({
                  offline_stand_in: r.offline_stand_in,
                  tokens: r.input_tokens + r.output_tokens,
                  known: r.cost_known,
                  cost: r.cost_usd_micros,
                })}
                {r.input_tokens + r.output_tokens > 0 && (
                  <span className="sub">{count(r.input_tokens + r.output_tokens)} tokens</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

function History({ since }: { since: string | undefined }) {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const offset = offsetOf(params);
  const query: RunQuery = { limit: PAGE_SIZE, offset };
  if (Object.hasOwn(RUN_STATUS, status)) query.status = status as RunStatus;
  if (since !== undefined) query.since = since;
  const runs = useRuns(query);
  return (
    <Panel
      title="Run history"
      aside={
        <div className="field">
          <label htmlFor="run-status">Outcome</label>
          <select
            id="run-status"
            value={query.status ?? ""}
            onChange={(event) => {
              setParams(withParam(params, "status", event.target.value));
            }}
          >
            <option value="">Any</option>
            {Object.entries(RUN_STATUS).map(([value, { text }]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </div>
      }
    >
      <Loaded query={runs} what="runs">
        {({ runs: rows, total }) => (
          <div aria-busy={runs.isPlaceholderData}>
            {rows.length === 0 ? <Empty>No run matches.</Empty> : <RunTable runs={rows} />}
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
    </Panel>
  );
}

export function OperationsPage() {
  const [params, setParams] = useSearchParams();
  const wanted = params.get("window") ?? "all";
  const chosen = Object.hasOwn(WINDOWS, wanted) ? wanted : "all";
  const hours = WINDOWS[chosen]?.hours ?? null;
  // Fixed when the window is chosen: a moving start would be a new query on every render.
  const since = useMemo(
    // eslint-disable-next-line react-hooks/purity
    () => (hours === null ? undefined : new Date(Date.now() - hours * 3_600_000).toISOString()),
    [hours],
  );
  const summary = useSummary(since);
  return (
    <>
      <PageHeader
        title="Operations"
        lead="Measured from the agent's own recorded runs. The tickets they worked on are demo data."
        actions={
          <div className="field">
            <label htmlFor="window">Runs started in</label>
            <select
              id="window"
              value={chosen}
              onChange={(event) => {
                setParams(withParam(params, "window", event.target.value));
              }}
            >
              {Object.entries(WINDOWS).map(([value, { text }]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </div>
        }
      />
      <Loaded query={summary} what="totals">
        {(data) =>
          data.total_runs === 0 ? (
            <Empty>
              No run started in this time. Numbers appear here once the agent has investigated a
              ticket.
            </Empty>
          ) : (
            <Totals summary={data} />
          )
        }
      </Loaded>
      <History since={since} />
    </>
  );
}

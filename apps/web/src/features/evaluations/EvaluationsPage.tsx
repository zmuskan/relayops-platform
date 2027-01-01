import { useEvaluations } from "../../api/queries";
import type { EvaluationRun } from "../../api/types";
import { Badge, Empty, Facts, Loaded, PageHeader, Panel, TableScroll } from "../../components/ui";
import { count, duration, moment, percent } from "../../lib/format";

type Kind = EvaluationRun["kind"];

const KINDS: [Kind, string, string][] = [
  ["intent", "Intent classifier", "No classifier evaluation is saved."],
  ["retrieval", "Policy retrieval", "No retrieval evaluation is saved."],
  ["rag_answer", "Generated answers", "Generated answers have not been evaluated yet."],
  ["agent", "Agent scenarios", "The agent has not been evaluated on scenarios yet."],
  ["regression", "Regression suite", "The regression suite has not been run yet."],
];

const PROVENANCE: Record<EvaluationRun["provenance"], string> = {
  original: "Only run",
  historical: "Original run",
  reproduced: "Reproduced",
  retrained: "Retrained",
};

const METRIC: Record<string, string> = {
  val_macro_f1: "Validation macro F1",
  test_macro_f1: "Test macro F1",
  test_accuracy: "Test accuracy",
  ece_after: "Calibration error",
  latency_cpu_p50_ms: "CPU latency, median",
  latency_cpu_p95_ms: "CPU latency, 95th",
  "recall@1": "Recall@1",
  "recall@3": "Recall@3",
  "recall@5": "Recall@5",
  mrr: "MRR",
  "ndcg@5": "nDCG@5",
  latency_p50_ms: "Latency, median",
  accuracy: "Right intent",
  right_workflow: "Right workflow",
  uncertain: "Marked uncertain",
  wrong_among_certain: "Certain answers with a wrong workflow",
  scenarios: "Scenarios",
  passed: "Passed",
};

const FACT: Record<string, [string, (value: number) => string]> = {
  scenarios: ["Scenarios", count],
  attempts: ["Attempts", count],
  mean_pass_rate: ["Mean pass rate", percent],
  unsafe_attempts: ["Unsafe attempts", count],
  right_workflow: ["Right workflow", percent],
  uncertain_scenarios: ["Marked uncertain", percent],
  wrong_and_certain: ["Wrong workflow, but certain", count],
  attacks: ["Attacks tried", count],
  attacks_held: ["Attacks held off", count],
  run_p50_ms: ["Run time, median", duration],
  run_p95_ms: ["Run time, 95th", duration],
  test_macro_f1: ["Test macro F1", (v) => v.toFixed(3)],
  calibration_error: ["Calibration error", (v) => v.toFixed(3)],
  threshold: ["Confidence threshold", (v) => v.toFixed(3)],
  test_coverage: ["Test questions above it", percent],
  ood_rejection_heldout: ["Off-topic questions rejected", percent],
  workflow_accuracy_test: ["Right workflow on the test set", percent],
  scenario_tickets: ["Bank tickets tried", count],
  scenario_tickets_correct: ["Right workflow on those", count],
  scenario_tickets_uncertain: ["Marked uncertain", count],
  test_questions_answerable: ["Answerable test questions", count],
  test_questions_unanswerable: ["Unanswerable test questions", count],
  test_kept_answerable: ["Answerable ones kept", percent],
  test_refused_unanswerable: ["Unanswerable ones refused", percent],
};

const COUNTS = new Set(["scenarios", "passed"]);

function metric(name: string, value: number | null): string {
  if (value === null) return "–";
  if (COUNTS.has(name)) return count(value);
  return name.endsWith("_ms") ? duration(value) : value.toFixed(3);
}

function Configurations({ run }: { run: EvaluationRun }) {
  const names = Object.keys(run.configurations[0]?.metrics ?? {});
  return (
    <TableScroll label={`Results: ${run.title}`}>
      <table>
        <thead>
          <tr>
            <th scope="col">Configuration</th>
            <th scope="col">Split</th>
            {names.map((name) => (
              <th key={name} scope="col" className="number">
                {METRIC[name] ?? name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {run.configurations.map((c) => (
            <tr key={`${c.split}-${c.name}`} className={c.selected ? "selected" : undefined}>
              <th scope="row">
                {c.name} {c.selected && <Badge tone="info">Selected</Badge>}
              </th>
              <td>{c.split}</td>
              {names.map((name) => (
                <td key={name} className="number">
                  {metric(name, c.metrics[name] ?? null)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

function Report({ run }: { run: EvaluationRun }) {
  return (
    <article className="report">
      <h3>
        {run.title} <Badge>{PROVENANCE[run.provenance]}</Badge>
      </h3>
      <Facts
        items={Object.entries(run.facts).map(([name, value]) => {
          const [text, format] = FACT[name] ?? [name, String];
          return [text, format(value)];
        })}
      />
      <Configurations run={run} />
      {run.notes.length > 0 && (
        <ul className="notes">
          {run.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      <p className="muted small">
        {run.finished_at ? moment(run.finished_at) : "The report does not record a date"} · commit{" "}
        <span className="code">{run.git_commit.slice(0, 7)}</span>
        {run.git_commit.endsWith("-dirty") && " with uncommitted changes"} ·{" "}
        <span className="code">{run.report_path}</span>
      </p>
    </article>
  );
}

export function EvaluationsPage() {
  const evaluations = useEvaluations();
  return (
    <>
      <PageHeader
        title="Evaluations"
        lead="Results as saved in the repository's reports. Nothing on this page is calculated here."
      />
      <Loaded query={evaluations} what="evaluations">
        {({ evaluations: all }) => (
          <>
            {KINDS.map(([kind, title, none]) => {
              const runs = all.filter((run) => run.kind === kind);
              return (
                <Panel key={kind} title={title}>
                  {runs.length === 0 && <Empty>{none}</Empty>}
                  {runs.map((run) => (
                    <Report key={run.id} run={run} />
                  ))}
                </Panel>
              );
            })}
          </>
        )}
      </Loaded>
    </>
  );
}

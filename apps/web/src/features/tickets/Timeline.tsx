import type { ReactNode } from "react";
import { Link } from "react-router";

import type { RunStatus, ToolCall } from "../../api/types";
import { PolicySection } from "../../components/Policy";
import { Badge, Empty } from "../../components/ui";
import { clock, duration, money, percent } from "../../lib/format";
import { escalationText, failureText, outcomeText, ruleText, words } from "../../lib/labels";
import { number, strings, text } from "../../lib/timeline";
import type { Step } from "../../lib/timeline";
import { useIdentity } from "../staff/identity";

const TITLE: Record<string, string> = {
  "run.started": "Run started",
  "run.stopped": "Run stopped",
  understand: "Read the ticket",
  classify: "Classified the ticket",
  clarify: "Asked what the ticket is about",
  retrieve: "Searched the policies",
  investigate: "Investigated the records",
  validate: "Applied the rules",
  escalate: "Escalated to a person",
  propose: "Proposed an action",
  wait_for_approval: "Continued after the wait",
  execute: "Asked the database to execute",
  ask_customer: "Asked the customer",
  respond: "Wrote the reply",
  save: "Saved the case",
  decision: "Staff decision",
  unfinished: "Calls made so far",
};

function Stated({ fields }: { fields: Record<string, unknown> }) {
  const items = Object.entries(fields)
    .filter(([name]) => name !== "prior_contacts_mentioned" && name !== "possible_loss")
    .map(([name, value]) =>
      name === "amount_paise" && typeof value === "number"
        ? money(value)
        : `${words(name.replace("transfer_", "")).toLowerCase()} ${String(value)}`,
    );
  return (
    <>
      {items.length > 0 ? `The customer states: ${items.join(", ")}.` : "No details stated."}
      {fields.possible_loss === true && " The model suspects loss or misuse: nothing is proposed."}
    </>
  );
}

function Decided({ detail }: { detail: Step["detail"] }) {
  const { staff } = useIdentity();
  const id = number(detail, "staff_id");
  const name = staff.find((s) => s.id === id)?.full_name ?? `Staff member ${id ?? "unknown"}`;
  const note = text(detail, "note");
  return (
    <>
      {name} {text(detail, "decision") === "approve" ? "approved" : "rejected"} the proposal.
      {note && <q className="note">{note}</q>}
    </>
  );
}

function summary({ name, failed, detail }: Step): ReactNode {
  if (failed) return `This step failed (${text(detail, "error") || "no error recorded"}).`;
  switch (name) {
    case "run.started":
      return text(detail, "model") && `Model: ${text(detail, "model")}`;
    case "run.stopped":
      return `${failureText(text(detail, "reason"))}.`;
    case "understand":
      return typeof detail.fields === "object" && detail.fields !== null ? (
        <Stated fields={detail.fields as Record<string, unknown>} />
      ) : (
        "The ticket could not be read."
      );
    case "classify": {
      const confidence = number(detail, "intent_confidence");
      const guess = `${words(text(detail, "intent"))}${confidence === null ? "" : `, ${percent(confidence)} confident`}`;
      return detail.uncertain === false
        ? `${guess}.`
        : `Best guess: ${guess}. That is too uncertain, so the guess was not used.`;
    }
    case "retrieve":
      return detail.sufficient === true
        ? "Found policy sections that fit."
        : "The policies do not clearly cover this.";
    case "investigate":
      return `${number(detail, "tool_calls") ?? 0} of at most 6 read-only lookups.`;
    case "validate":
      return `${ruleText(text(detail, "rule"))} ${outcomeText(text(detail, "outcome"))}.`;
    case "escalate":
      return strings(detail, "escalations").map(escalationText).join("; ");
    case "propose": {
      const id = number(detail, "proposal_id");
      return id === null ? (
        `Not accepted: ${words(text(detail, "proposal_refusal")).toLowerCase()}.`
      ) : (
        <Link to={`/approvals/${id}`}>Proposal {id}</Link>
      );
    }
    case "wait_for_approval":
      return `The proposal was ${text(detail, "approval")}.`;
    case "execute":
      return text(detail, "status") === "executed"
        ? "Executed."
        : `Not executed: ${words(text(detail, "reason")).toLowerCase()}.`;
    case "respond":
    case "ask_customer":
    case "clarify":
      return text(detail, "response_source") === "model"
        ? "The model wrote part of this reply (older runs only)."
        : "Written by code, not by a model.";
    case "decision":
      return <Decided detail={detail} />;
    default:
      return null;
  }
}

function outcomeOf(call: ToolCall): ReactNode {
  if (!call.allowed) return <Badge tone="bad">Refused: {words(call.error ?? "not allowed")}</Badge>;
  if (call.error !== null) return <Badge tone="bad">Failed: {words(call.error)}</Badge>;
  return <Badge tone="good">OK</Badge>;
}

function Tool({ call }: { call: ToolCall }) {
  return (
    <details className="tool">
      <summary>
        <span className="code">{call.tool}</span> {outcomeOf(call)}{" "}
        <span className="muted">{duration(call.duration_ms)}</span>
      </summary>
      <h4>Input</h4>
      <pre>{JSON.stringify(call.input, null, 2)}</pre>
      <h4>Result</h4>
      <pre>{call.output === null ? "No result" : JSON.stringify(call.output, null, 2)}</pre>
    </details>
  );
}

export function Timeline({ steps, status }: { steps: Step[]; status: RunStatus }) {
  if (steps.length === 0) return <Empty>Nothing has been recorded for this run yet.</Empty>;
  return (
    <ol className="timeline">
      {steps.map((step) => (
        <li key={step.key} className={step.failed ? "step step-failed" : "step"}>
          <div className="step-head">
            <strong>{TITLE[step.name] ?? words(step.name)}</strong>
            <span className="muted">
              {step.at !== null && <time dateTime={step.at}>{clock(step.at)}</time>}
              {step.durationMs !== null && ` · ${duration(step.durationMs)}`}
            </span>
          </div>
          <div className="step-body">{summary(step)}</div>
          {step.tools.map((call, index) => (
            <Tool key={`${call.tool}-${index}`} call={call} />
          ))}
          {step.chunks.map((chunk) => (
            <PolicySection
              key={`${chunk.source_id}-${chunk.version}-${chunk.section}`}
              citation={chunk}
              score={chunk.score}
            />
          ))}
        </li>
      ))}
      {status === "running" && (
        <li className="step step-working">
          <div className="step-head">
            <strong role="status">Working…</strong>
          </div>
        </li>
      )}
    </ol>
  );
}

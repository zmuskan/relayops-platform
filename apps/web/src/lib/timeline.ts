import type { Chunk, TimelineEvent, ToolCall } from "../api/types";

type NodeDetail = Record<string, unknown>;

/** One stage of a run with the calls it made, in the order the server recorded them. */
export interface Step {
  key: string;
  name: string;
  /** Null for calls of a step that has not finished yet. */
  at: string | null;
  failed: boolean;
  durationMs: number | null;
  detail: NodeDetail;
  tools: ToolCall[];
  chunks: Chunk[];
}

/**
 * A step is recorded when it ends, so the calls it made come before it. Calls left over at the
 * end belong to a step that is still working, or that was cut off.
 */
export function stepsOf(events: TimelineEvent[]): Step[] {
  const steps: Step[] = [];
  let waiting: ToolCall[] = [];
  for (const event of events) {
    if (event.kind === "tool") {
      waiting.push(event.detail);
    } else if (event.kind === "chunk") {
      steps.at(-1)?.chunks.push(event.detail);
    } else if (event.kind === "node") {
      const [, name = "", outcome] = text(event.detail, "event").split(".");
      const isStep = text(event.detail, "event").startsWith("node.");
      steps.push({
        key: `${steps.length}-${name}`,
        name: isStep ? name : text(event.detail, "event"),
        at: event.at,
        failed: outcome === "failed",
        durationMs: number(event.detail, "duration_ms"),
        detail: event.detail,
        tools: isStep ? waiting : [],
        chunks: [],
      });
      if (isStep) waiting = [];
    } else {
      steps.push({
        key: `${steps.length}-decision`,
        name: "decision",
        at: event.at,
        failed: false,
        durationMs: null,
        detail: event.detail,
        tools: [],
        chunks: [],
      });
    }
  }
  if (waiting.length > 0) {
    steps.push({
      key: "unfinished",
      name: "unfinished",
      at: null,
      failed: false,
      durationMs: null,
      detail: {},
      tools: waiting,
      chunks: [],
    });
  }
  return steps;
}

export interface Classified {
  intent: string;
  workflow: string;
  confidence: number | null;
  uncertain: boolean;
}

export interface RuleDecision {
  rule: string;
  outcome: string;
  actionType: string | null;
  escalations: string[];
  missing: string[];
  basis: { source_id: string; version: number; section: string }[];
}

const last = (steps: Step[], name: string): Step | undefined =>
  steps.findLast((step) => step.name === name && !step.failed);

/** What this run's classifier said. The ticket's own columns can still hold an earlier run's. */
export function classificationOf(steps: Step[]): Classified | null {
  const found = last(steps, "classify");
  if (!found) return null;
  return {
    intent: text(found.detail, "intent"),
    workflow: text(found.detail, "workflow"),
    confidence: number(found.detail, "intent_confidence"),
    uncertain: found.detail.uncertain !== false, // anything unclear counts as uncertain
  };
}

export function decisionOf(steps: Step[]): RuleDecision | null {
  const found = last(steps, "validate");
  if (!found) return null;
  const basis = found.detail.policy_basis;
  return {
    rule: text(found.detail, "rule"),
    outcome: text(found.detail, "outcome"),
    actionType: text(found.detail, "action_type") || null,
    escalations: strings(found.detail, "escalation_reasons"),
    missing: strings(found.detail, "missing_information"),
    basis: Array.isArray(basis) ? basis.filter(isCitation) : [],
  };
}

/** Policy sections the search returned, for the run as a whole. */
export const evidenceOf = (steps: Step[]): Chunk[] => last(steps, "retrieve")?.chunks ?? [];

// --- reading the free-form details of a step ---------------------------------------------

export function text(detail: NodeDetail, key: string): string {
  const value = detail[key];
  return typeof value === "string" ? value : "";
}

export function number(detail: NodeDetail, key: string): number | null {
  const value = detail[key];
  return typeof value === "number" ? value : null;
}

export function strings(detail: NodeDetail, key: string): string[] {
  const value = detail[key];
  return Array.isArray(value) ? value.filter((item) => typeof item === "string") : [];
}

function isCitation(value: unknown): value is RuleDecision["basis"][number] {
  if (typeof value !== "object" || value === null) return false;
  const item = value as Record<string, unknown>;
  return (
    typeof item.source_id === "string" &&
    typeof item.version === "number" &&
    typeof item.section === "string"
  );
}

import { describe, expect, it } from "vitest";

import { chunk, node, timeline, tool } from "../test/data";
import { classificationOf, decisionOf, evidenceOf, stepsOf } from "./timeline";

describe("stepsOf", () => {
  it("gives a step the calls recorded before it and the policies recorded after it", () => {
    const steps = stepsOf([
      node("node.retrieve"),
      chunk("A"),
      tool({ tool: "one" }),
      tool({ tool: "two" }),
      node("node.investigate"),
    ]);
    expect(steps.map((s) => s.name)).toEqual(["retrieve", "investigate"]);
    expect(steps[0]?.chunks.map((c) => c.section)).toEqual(["A"]);
    expect(steps[1]?.tools.map((t) => t.tool)).toEqual(["one", "two"]);
  });

  it("shows calls of a step that has not ended", () => {
    const steps = stepsOf([node("node.classify"), tool()]);
    expect(steps.at(-1)).toMatchObject({ name: "unfinished", at: null });
    expect(steps.at(-1)?.tools).toHaveLength(1);
  });

  it("does not give a cut-off step's calls to the event that stopped the run", () => {
    const steps = stepsOf([tool(), node("run.stopped", { reason: "internal_error" })]);
    expect(steps.map((s) => [s.name, s.tools.length])).toEqual([
      ["run.stopped", 0],
      ["unfinished", 1],
    ]);
  });

  it("keeps a call in its own stage when the two clocks disagree", () => {
    // Calls carry the server's clock, steps the database's: this one sorts a step too late.
    const steps = stepsOf([
      node("node.execute"),
      tool({ stage: "execute", tool: "execute_approved_action" }),
      node("node.respond"),
    ]);
    expect(steps.map((s) => [s.name, s.tools.length])).toEqual([
      ["execute", 1],
      ["respond", 0],
    ]);
  });

  it("marks a failed step", () => {
    expect(stepsOf([node("node.investigate.failed")])[0]?.failed).toBe(true);
  });
});

describe("what a run found", () => {
  it("reads the classification, decision and evidence", () => {
    const steps = stepsOf(timeline);
    expect(classificationOf(steps)).toMatchObject({ confidence: 0.349, uncertain: true });
    expect(decisionOf(steps)).toMatchObject({ rule: "reversal_due", actionType: "reversal" });
    expect(evidenceOf(steps)).toHaveLength(1);
  });

  it("counts a classification without a clear flag as uncertain", () => {
    const steps = stepsOf([node("node.classify", { intent: "card_arrival" })]);
    expect(classificationOf(steps)?.uncertain).toBe(true);
  });

  it("takes nothing from a failed step", () => {
    expect(decisionOf(stepsOf([node("node.validate.failed", { rule: "refund_due" })]))).toBeNull();
  });

  it("drops a policy reference it cannot read", () => {
    const steps = stepsOf([
      node("node.validate", { policy_basis: [{ source_id: "POL-X" }, null] }),
    ]);
    expect(decisionOf(steps)?.basis).toEqual([]);
  });
});

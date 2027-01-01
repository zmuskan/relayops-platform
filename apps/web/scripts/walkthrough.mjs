/**
 * Works through three tickets in a browser and saves pictures and a record of what it saw.
 *
 * Needs a freshly rebuilt development database with the policies, the trained classifier, and
 * `python tasks.py api` and `web-dev` running. Run: node scripts/walkthrough.mjs <folder>
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { chromium } from "@playwright/test";

const [folder] = process.argv.slice(2);
if (!folder) throw new Error("usage: node scripts/walkthrough.mjs <folder>");
mkdirSync(folder, { recursive: true });
const WEB = "http://localhost:5173";

const browser = await chromium.launch();
const page = await browser.newPage({
  baseURL: WEB,
  viewport: { width: 1360, height: 850 },
  deviceScaleFactor: 2,
});
const problems = [];
page.on("pageerror", (error) => problems.push(error.message));
page.on("console", (message) => {
  if (message.type() === "error") problems.push(message.text());
});

const api = async (path) => (await page.request.get(`/api${path}`)).json();
const settle = () => page.waitForLoadState("networkidle");
const shot = async (name, fullPage = false) => {
  await settle();
  await page.screenshot({ path: join(folder, `${name}.png`), fullPage });
};

async function investigate(code, subject) {
  await page.goto("/tickets");
  await page.getByLabel("Search").fill(code);
  await page.getByRole("row", { name: code }).getByRole("link", { name: subject }).click();
  await page.getByRole("button", { name: "Start investigation" }).click();
  const id = Number(new URL(page.url()).pathname.split("/").at(-1));
  let run;
  do {
    await page.waitForTimeout(500);
    const { runs } = await api(`/tickets/${id}`);
    run = runs[0];
  } while (run.status === "running");
  const names = (await api(`/runs/${run.run_id}`)).timeline
    .filter((event) => event.kind === "node")
    .map((event) => event.detail);
  const classified = names.find((detail) => detail.event === "node.classify");
  const decided = names.find((detail) => detail.event === "node.validate");
  await page.reload();
  return {
    ticket: code,
    intent: classified.intent,
    confidence: classified.intent_confidence,
    uncertain: classified.uncertain,
    rule: decided.rule,
    outcome: decided.outcome,
    status: run.status,
  };
}

async function decide(person, press) {
  await page
    .getByRole("region", { name: "Timeline" })
    .getByRole("link", { name: /^Proposal/ })
    .click();
  const id = Number(new URL(page.url()).pathname.split("/").at(-1));
  await page.getByLabel("Decide as").selectOption({ label: person });
  await page.getByRole("checkbox").check();
  await shot(`approval-${id}-before`);
  await press();
  await page.getByRole("region", { name: "Decision and execution" }).waitFor();
  let detail;
  do {
    await page.waitForTimeout(500);
    detail = await api(`/proposals/${id}`);
  } while (detail.runs.some((run) => ["running", "awaiting_approval"].includes(run.status)));
  await page.reload();
  await shot(`approval-${id}-after`);
  return {
    decision: detail.decision.decision,
    proposal: detail.proposal.status,
    run: detail.runs[0].status,
    transaction: detail.transaction?.status ?? null,
    money_returned_by: detail.transaction?.reversed_by_transaction_id ?? null,
  };
}

const { staff } = await api("/staff");
const supervisor = staff.find((member) => member.role === "supervisor");
const person = `${supervisor.full_name} (${supervisor.role})`;

await page.goto("/tickets");
await shot("tickets");

const transfer = await investigate("TKT-9001-3", "Money deducted, transfer not received");
await shot("ticket-9001", true);
Object.assign(
  transfer,
  await decide(person, () => page.getByRole("button", { name: /^Approve/ }).click()),
);

const charge = await investigate("TKT-9005-1", "Charged twice");
Object.assign(
  charge,
  await decide(person, async () => {
    await page.getByRole("button", { name: "Reject…" }).click();
    await page.getByRole("button", { name: "Yes, reject" }).click();
  }),
);

const dispute = await investigate("TKT-9007-1", "Unrecognised card payment");
await shot("ticket-9007", true);

await page.goto("/approvals?view=history");
await shot("approvals-history");
await page.goto("/operations");
await shot("operations", true);
await page.goto("/evaluations");
await shot("evaluations");
await page.setViewportSize({ width: 390, height: 844 });
await page.goto("/tickets");
await shot("phone-tickets");

const { policy_now, agent_model_id, classifier_loaded } = await api("/system");
const record = {
  finished_at: new Date().toISOString(),
  system: { policy_now, agent_model_id, classifier_loaded },
  tickets: [transfer, charge, dispute],
  browser_problems: problems,
};
writeFileSync(join(folder, "walkthrough.json"), `${JSON.stringify(record, null, 2)}\n`);
await browser.close();
console.log(JSON.stringify(record, null, 2));

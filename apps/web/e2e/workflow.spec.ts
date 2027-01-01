import { expect, test } from "@playwright/test";

import type { StaffMember } from "../src/api/types";
import { expectAccessible, investigate, openTicket, proposalFor } from "./helpers";

// Each test works on a ticket of its own; they share one database.

test("the example ticket, from investigation to the money's return", async ({ page }) => {
  await openTicket(page, "CUST-9001", "Money deducted, transfer not received");
  await investigate(page);

  const timeline = page.getByRole("region", { name: "Timeline" });
  await expect(timeline.getByText("Proposed an action")).toBeVisible();
  await expect(timeline.getByText(/34\.9% confident.*too uncertain/)).toBeVisible();
  await expect(timeline.getByText("get_transfer_details")).toBeVisible();

  const finding = page.getByRole("region", { name: "Finding" });
  await finding.getByText("Manual reversal proposal").click();
  await expect(finding.getByText(/in force since/)).toBeVisible();
  await expect(finding.getByText(/has no section with this name/)).toHaveCount(0);
  await expectAccessible(page);

  await timeline.getByRole("link", { name: /^Proposal/ }).click();
  await expect(page.getByText("₹8,500").first()).toBeVisible();
  const approve = page.getByRole("button", { name: /^Approve/ });
  await expect(approve).toBeDisabled();
  await page.getByLabel("Decide as").selectOption({ index: 1 });
  await page.getByRole("checkbox").check();
  await expectAccessible(page);
  await approve.click();

  const outcome = page.getByRole("region", { name: "Decision and execution" });
  await expect(outcome.getByText(/^Approved by/)).toBeVisible();
  await expect(outcome.getByText(/^Executed/)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/Yes, by transaction \d+/)).toBeVisible();

  await page.getByRole("link", { name: "Open the ticket" }).click();
  await expect(page.getByRole("region", { name: "Reply to the customer" })).toContainText("8,500");
  await expect(page.getByRole("region", { name: "Timeline" })).toContainText("Executed.");
});

test("a rejected proposal changes nothing and goes to people", async ({ page }) => {
  await proposalFor(page, "CUST-9005", "Charged twice");
  await page.getByLabel("Decide as").selectOption({ index: 1 });
  await page.getByLabel("Note (optional)").fill("Two separate purchases");
  await page.getByRole("button", { name: "Reject…" }).click();
  await page.getByRole("button", { name: "Yes, reject" }).click();

  const outcome = page.getByRole("region", { name: "Decision and execution" });
  await expect(outcome.getByText(/^Rejected by/)).toBeVisible();
  await expect(outcome.getByText("Two separate purchases")).toBeVisible();
  await expect(outcome.getByText("Not executed")).toBeVisible();
  await expect(outcome.getByText("Escalated")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/Yes, by transaction/)).toHaveCount(0);

  await page.goto("/approvals?view=history");
  await expect(page.getByRole("row", { name: /Kavita Shah/ })).toContainText("Rejected");
});

test("a high amount needs a supervisor, and a second decision from an old page is refused", async ({
  page,
  request,
}) => {
  const id = await proposalFor(page, "CUST-9003", "NEFT ₹75,000 still not returned");
  const { staff } = (await (await request.get("/api/staff")).json()) as { staff: StaffMember[] };
  const agent = staff.find((s) => s.role === "agent");
  if (!agent) throw new Error("the demo data has no agent");

  await page.getByLabel("Decide as").selectOption(String(agent.id));
  await page.getByRole("checkbox").check();
  await expect(page.getByRole("button", { name: /^Approve/ })).toBeDisabled();
  await expect(page.getByText(/only a supervisor can approve it/)).toBeVisible();

  // Around the page, straight to the API: the database refuses.
  const refused = await request.post(`/api/proposals/${id}/decision`, {
    data: { staff_id: agent.id, decision: "approve", note: null },
  });
  expect(refused.status()).toBe(403);
  expect(await refused.json()).toEqual({ detail: "needs_supervisor" });
  await page.reload();
  await expect(page.getByText("Needs a decision").first()).toBeVisible();

  const supervisor = staff.find((s) => s.role === "supervisor");
  if (!supervisor) throw new Error("the demo data has no supervisor");
  await page.getByLabel("Decide as").selectOption(String(supervisor.id));
  await page.getByRole("checkbox").check();
  // This page does not hear of the other decision until it has tried its own.
  await page.route("**/api/proposals/*", (route) => route.abort());
  const first = await request.post(`/api/proposals/${id}/decision`, {
    data: { staff_id: supervisor.id, decision: "reject", note: null },
  });
  expect(first.ok()).toBe(true);

  const answer = page.waitForResponse(`**/api/proposals/${id}/decision`);
  await page.getByRole("button", { name: /^Approve/ }).click();
  expect((await answer).status()).toBe(409);
  await page.unroute("**/api/proposals/*");
  await expect(page.getByText(/Your own decision was not recorded/)).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByText(/^Rejected by/)).toBeVisible();
  await expect(page.getByText("Not executed", { exact: true })).toBeVisible();
});

test("a card is not unblocked before the customer confirms having it", async ({ page }) => {
  await openTicket(page, "CUST-9006", "Card not working");
  await investigate(page);
  await expect(page.getByRole("region", { name: "Reply to the customer" })).toContainText(
    "I have my card with me and I entered the wrong PIN",
  );
  await expect(page.getByRole("region", { name: "Finding" })).toContainText("Ask the customer");
  await expect(
    page.getByRole("region", { name: "Timeline" }).getByRole("link", { name: /^Proposal/ }),
  ).toHaveCount(0);
  await expectAccessible(page);
});

test("a question without an action is answered and appears in the run history", async ({
  page,
}) => {
  await openTicket(page, "CUST-9004", "Transfer not received");
  await investigate(page);
  await expect(page.getByRole("region", { name: "Reply to the customer" })).toContainText("3,200");
  await expect(page.getByRole("region", { name: "Finding" })).toContainText("No action needed");

  await page.goto("/operations");
  const history = page.getByRole("region", { name: "Run history" });
  await expect(history.getByRole("row", { name: /TKT-9004/ })).toContainText("Completed");
  await expect(history.getByRole("row", { name: /TKT-9004/ })).toContainText(
    "No language model used",
  );
  await history.getByLabel("Outcome").selectOption("Failed");
  await expect(history.getByText("No run matches.")).toBeVisible();
  await expectAccessible(page);
});

test("a ticket is assigned, and only the assignment changes", async ({ page }) => {
  await openTicket(page, "CUST-9002", "IMPS pending");
  await expect(page.getByLabel("Assigned to")).toBeDisabled();
  await page.getByLabel("Acting as").selectOption({ index: 1 });
  await page.getByLabel("Assigned to").selectOption({ index: 2 });
  await expect(page.getByLabel("Assigned to")).toBeEnabled();
  await page.reload();
  await expect(page.getByLabel("Assigned to")).not.toHaveValue("");
  await expect(page.getByText("Nobody has investigated this ticket yet")).toBeVisible();
});

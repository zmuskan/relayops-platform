import { AxeBuilder } from "@axe-core/playwright";
import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";

/** Opens one customer's open ticket through the queue, as a person would. */
export async function openTicket(page: Page, customer: string, subject: string) {
  await page.goto("/tickets");
  await page.getByLabel("Search").fill(customer);
  await page.getByRole("link", { name: subject, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: subject })).toBeVisible();
}

export async function investigate(page: Page) {
  await page.getByRole("button", { name: "Start investigation" }).click();
  await expect(page.getByRole("region", { name: "Timeline" })).toBeVisible();
}

/** Investigates a ticket that ends in a proposal, and opens it in the approval centre. */
export async function proposalFor(page: Page, customer: string, subject: string) {
  await openTicket(page, customer, subject);
  await investigate(page);
  await page
    .getByRole("region", { name: "Timeline" })
    .getByRole("link", { name: /^Proposal/ })
    .click();
  await expect(page.getByRole("region", { name: "Your decision" })).toBeVisible();
  return Number(new URL(page.url()).pathname.split("/").at(-1));
}

export async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
}

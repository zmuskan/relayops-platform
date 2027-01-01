import { expect, test } from "@playwright/test";

import { expectAccessible } from "./helpers";

test("an unreachable server is reported, and the page recovers", async ({ page }) => {
  await page.route("**/api/tickets?*", (route) => route.abort());
  await page.goto("/tickets");
  await expect(page.getByRole("alert")).toContainText("The server did not answer");
  await page.unroute("**/api/tickets?*");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("table")).toBeVisible();
});

test("a slow server shows that the page is loading", async ({ page }) => {
  let release = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/tickets?*", async (route) => {
    await held;
    await route.continue();
  });
  await page.goto("/tickets");
  await expect(page.getByText("Loading tickets…")).toBeVisible();
  release();
  await expect(page.getByRole("table")).toBeVisible();
});

test("a filter that matches nothing says so", async ({ page }) => {
  await page.goto("/tickets?q=nobody-has-this-name");
  await expect(page.getByText("No ticket matches these filters.")).toBeVisible();
});

test("records that do not exist", async ({ page }) => {
  await page.goto("/tickets/999999");
  await expect(page.getByRole("alert")).toContainText("This record does not exist");
  await page.goto("/approvals/abc");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/not exist|not found/i);
});

test("evaluations come from the saved reports", async ({ page }) => {
  await page.goto("/evaluations");
  await expect(page.getByText("reports/phase6/classifier/intent_comparison.json")).toBeVisible();
  await expect(page.getByText("The agent has not been evaluated on scenarios yet.")).toBeVisible();
  await expectAccessible(page);
});

test("the API refuses a decision sent by another site", async ({ request }) => {
  const answer = await request.post("/api/proposals/1/decision", {
    headers: { Origin: "https://evil.example" },
    data: { staff_id: 1, decision: "approve", note: null },
  });
  expect(answer.status()).toBe(403);
  expect(await answer.json()).toEqual({ detail: "cross_site_request" });
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  for (const path of ["/tickets", "/approvals", "/operations", "/evaluations"]) {
    test(`${path} fits the width`, async ({ page }) => {
      await page.goto(path);
      await expect(page.getByRole("main").getByRole("heading", { level: 1 })).toBeVisible();
      await page.waitForLoadState("networkidle");
      const spill = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      );
      expect(spill).toBeLessThanOrEqual(0);
      await expectAccessible(page);
    });
  }
});

test("the search box keeps a key typed as the address updates", async ({ page }) => {
  await page.addInitScript(() => {
    const replace = history.replaceState.bind(history);
    history.replaceState = (...args) => {
      replace(...args);
      if (!String(args[2]).includes("q=Char")) return;
      history.replaceState = replace;
      // The next key arrives after the search was sent and before the new address is drawn.
      queueMicrotask(() => {
        const box = document.querySelector("#search");
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(
          box,
          "Charg",
        );
        box?.dispatchEvent(new Event("input", { bubbles: true }));
      });
    };
  });
  await page.goto("/tickets");
  await page.getByLabel("Search").fill("Char");
  await expect(page).toHaveURL(/q=Charg/);
  await expect(page.getByLabel("Search")).toHaveValue("Charg");
});

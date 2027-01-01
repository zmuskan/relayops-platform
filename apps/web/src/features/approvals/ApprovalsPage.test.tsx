import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import { proposal } from "../../test/data";
import { open } from "../../test/render";
import { API, server } from "../../test/server";

it("says so when nothing waits, and when nothing was decided yet", async () => {
  const user = open("/approvals");
  expect(await screen.findByText("No proposal is waiting for a decision.")).toBeVisible();
  await user.click(screen.getByRole("link", { name: "History" }));
  expect(await screen.findByText("No proposal has been decided yet.")).toBeVisible();
});

it("lists waiting proposals and counts them in the menu", async () => {
  server.use(
    http.get(`${API}/proposals`, () =>
      HttpResponse.json({ proposals: [proposal({ needs_supervisor: true })], total: 3 }),
    ),
  );
  open("/approvals");
  expect(await screen.findByRole("link", { name: "Reverse a failed transfer" })).toHaveAttribute(
    "href",
    "/approvals/5",
  );
  expect(screen.getByText("Needs a supervisor")).toBeVisible();
  expect(screen.getByRole("link", { name: /Approvals\s*3\s*waiting/ })).toBeVisible();
});

it("asks for decided proposals in the history", async () => {
  const asked: (string | null)[] = [];
  server.use(
    http.get(`${API}/proposals`, ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("status"));
      return HttpResponse.json({ proposals: [], total: 0 });
    }),
  );
  open("/approvals?view=history");
  await screen.findByText("No proposal has been decided yet.");
  expect(asked).toContain("decided");
});

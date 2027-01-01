import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import { ticketSummary } from "../../test/data";
import { open } from "../../test/render";
import { API, server } from "../../test/server";

function queue(tickets = [ticketSummary()], total = tickets.length) {
  const asked: URLSearchParams[] = [];
  server.use(
    http.get(`${API}/tickets`, ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ tickets, total });
    }),
  );
  return asked;
}

it("shows that it is loading, then the queue", async () => {
  queue();
  open("/tickets");
  expect(screen.getByText("Loading tickets…")).toBeVisible();
  expect(await screen.findByRole("link", { name: "Money deducted" })).toBeVisible();
  expect(screen.getByText("1 ticket")).toBeVisible();
});

it("never shows an uncertain guess as the ticket's topic", async () => {
  queue([
    ticketSummary({
      classification: "uncertain",
      intent: "transaction_charged_twice",
      workflow: "duplicate_charge",
      intent_confidence: 0.349,
    }),
  ]);
  open("/tickets");
  expect(await screen.findByText("best guess 35%, not used")).toBeVisible();
  expect(screen.queryByRole("cell", { name: /Duplicate charge/ })).not.toBeInTheDocument();
});

it("sends the filters and the search to the server", async () => {
  const asked = queue();
  const user = open("/tickets");
  await user.selectOptions(await screen.findByLabelText("Status"), "Escalated");
  await user.type(screen.getByLabelText("Search"), "asha");
  await waitFor(() => {
    expect(asked.at(-1)?.toString()).toContain("q=asha");
  });
  expect(asked.at(-1)?.get("status")).toBe("escalated");
});

it("tells an empty queue from a filter that matches nothing", async () => {
  queue([]);
  const user = open("/tickets?status=open");
  expect(await screen.findByText("No ticket matches these filters.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(await screen.findByText("There are no tickets here.")).toBeVisible();
});

it("reports a failure and can try again", async () => {
  let broken = true;
  server.use(
    http.get(`${API}/tickets`, () =>
      broken
        ? new HttpResponse(null, { status: 500 })
        : HttpResponse.json({ tickets: [ticketSummary()], total: 1 }),
    ),
  );
  const user = open("/tickets");
  expect(await screen.findByRole("alert")).toHaveTextContent("The server had a problem");
  broken = false;
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: "Money deducted" })).toBeVisible();
});

it("tells a page past the end from an empty queue", async () => {
  queue([], 30);
  open("/tickets?offset=500");
  expect(await screen.findByText("This page is past the last ticket.")).toBeVisible();
});

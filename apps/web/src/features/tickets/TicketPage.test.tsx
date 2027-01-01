import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import {
  customer,
  node,
  OTHER_RUN,
  proposalDetail,
  RUN,
  runDetail,
  ticketDetail,
  ticketSummary,
  tool,
} from "../../test/data";
import { open } from "../../test/render";
import { API, serve, server } from "../../test/server";

const run = (run_id: string, status: "failed" | "awaiting_approval" | "running") => ({
  run_id,
  status,
  started_at: "2027-01-01T10:00:00Z",
  failure_reason: null,
  finished_at: null,
});

it("explains a ticket nobody has investigated", async () => {
  serve({ ticket: ticketDetail() });
  open("/tickets/7");
  expect(await screen.findByText(/Nobody has investigated this ticket yet/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Start investigation" })).toBeEnabled();
});

it("does not start a second run beside an active one", async () => {
  serve({
    ticket: ticketDetail({ runs: [run(RUN, "awaiting_approval")] }),
    run: runDetail(),
    proposal: proposalDetail(),
  });
  open("/tickets/7");
  expect(await screen.findByRole("button", { name: "Investigate again" })).toBeDisabled();
});

it("shows the steps, the tool calls and the text of a cited policy", async () => {
  serve({
    ticket: ticketDetail({ runs: [run(RUN, "awaiting_approval")] }),
    run: runDetail({
      timeline: [
        ...runDetail().timeline,
        tool({ tool: "propose_refund", allowed: false, error: "not_allowed_in_stage" }),
      ],
    }),
    proposal: proposalDetail(),
  });
  const user = open("/tickets/7");
  const timeline = within(await screen.findByRole("region", { name: "Timeline" }));
  expect(timeline.getByText("Classified the ticket")).toBeVisible();
  expect(timeline.getByText(/too uncertain, so the guess was not used/)).toBeVisible();
  expect(timeline.getByText(/^Refused/)).toBeVisible();
  await user.click(timeline.getByText("Manual reversal proposal"));
  expect(await timeline.findByText("Staff may propose a reversal.")).toBeVisible();
});

it("says when the model suspects a loss, and when a reply had words of the model", async () => {
  serve({
    ticket: ticketDetail({ runs: [run(RUN, "awaiting_approval")] }),
    run: runDetail({
      timeline: [
        node("understand", { fields: { possible_loss: true } }),
        node("respond", { response_source: "model" }),
      ],
    }),
    proposal: proposalDetail(),
  });
  open("/tickets/7");
  const timeline = within(await screen.findByRole("region", { name: "Timeline" }));
  expect(timeline.getByText(/The model suspects loss or misuse/)).toBeVisible();
  expect(timeline.queryByText(/possible loss true/)).toBeNull();
  expect(timeline.getByText(/older runs only/)).toBeVisible();
});

it("shows why a run failed, with no claim that something was done", async () => {
  serve({
    ticket: ticketDetail({ runs: [run(RUN, "failed")] }),
    run: runDetail({
      status: "failed",
      failure_reason: "tool_server_failed",
      proposal_id: null,
      timeline: [node("run.stopped", { reason: "tool_server_failed" })],
    }),
  });
  open("/tickets/7");
  expect(await screen.findByText(/Nothing was proposed or executed by this run/)).toBeVisible();
  expect(screen.getAllByText(/The tool server failed/).length).toBeGreaterThan(0);
});

it("never loads a run that is not this ticket's", async () => {
  const asked: string[] = [];
  serve({ ticket: ticketDetail({ runs: [run(RUN, "failed")] }) });
  server.use(
    http.get(`${API}/runs/:id`, ({ params }) => {
      asked.push(String(params.id));
      return HttpResponse.json(runDetail({ status: "failed", proposal_id: null }));
    }),
  );
  open(`/tickets/7?run=${OTHER_RUN}`);
  await screen.findByRole("region", { name: "Timeline" });
  expect(asked).toEqual([RUN]);
});

it("never shows one customer's records while another's load", async () => {
  server.use(
    http.get(`${API}/tickets/7`, () => HttpResponse.json(ticketDetail())),
    http.get(`${API}/tickets/8`, () =>
      HttpResponse.json(ticketDetail({ ticket: ticketSummary({ id: 8, subject: "Second" }) })),
    ),
    http.get(`${API}/tickets/7/customer`, () =>
      HttpResponse.json({
        ...customer,
        full_name: "First Person",
        other_tickets: [
          { id: 8, subject: "Go on", status: "open", opened_at: "2026-11-01T00:00:00Z" },
        ],
      }),
    ),
    http.get(`${API}/tickets/8/customer`, () => new Promise<never>(() => undefined)),
  );
  const user = open("/tickets/7");
  expect(await screen.findByText("First Person")).toBeVisible();
  await user.click(screen.getByRole("link", { name: "Go on" }));
  expect(await screen.findByRole("heading", { name: "Second" })).toBeVisible();
  expect(screen.queryByText("First Person")).not.toBeInTheDocument();
  expect(screen.getByText("Loading customer…")).toBeVisible();
});

it("assigns a ticket in the name of the chosen person", async () => {
  serve({ ticket: ticketDetail() });
  const sent: unknown[] = [];
  server.use(
    http.put(`${API}/tickets/7/assignment`, async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(ticketSummary());
    }),
  );
  const user = open("/tickets/7");
  expect(await screen.findByLabelText("Assigned to")).toBeDisabled();
  await user.selectOptions(screen.getByLabelText("Acting as"), "Vikram Shah (agent)");
  await user.selectOptions(screen.getByLabelText("Assigned to"), "Anita Rao (supervisor)");
  await waitFor(() => {
    expect(sent).toEqual([{ staff_id: 1, changed_by: 2 }]);
  });
});

it("judges a deadline by the policy clock", async () => {
  const due = { resolution_due_at: "2026-11-25T03:45:00Z" };
  serve({ ticket: ticketDetail({ ticket: ticketSummary(due) }) });
  open("/tickets/7");
  // In the past for the real clock, in the future for the demo's.
  expect(await screen.findByText(/25 Nov 2026/)).toBeVisible();
  await screen.findByText(/Policy clock is fixed/);
  expect(screen.queryByText("Overdue")).not.toBeInTheDocument();
});

it("does not ask the server about an address that is no ticket", async () => {
  open("/tickets/7abc");
  expect(await screen.findByRole("heading", { name: /not exist|not found/i })).toBeVisible();
});

it("warns about an old answer instead of hiding it", async () => {
  serve({ ticket: ticketDetail() });
  const user = open("/tickets/7");
  await screen.findByText("I sent 8,500.");
  server.use(
    http.get(`${API}/tickets/7`, () => new HttpResponse(null, { status: 503 })),
    http.post(`${API}/tickets/7/runs`, () =>
      HttpResponse.json({ detail: "no language model is configured" }, { status: 503 }),
    ),
  );
  await user.click(screen.getByRole("button", { name: "Start investigation" }));
  expect(await screen.findByText(/This may be out of date/)).toBeVisible();
  expect(screen.getByText("I sent 8,500.")).toBeVisible();
  expect(screen.getByText(/The agent is switched off/)).toBeVisible();
});

it("still says that a run was started if the server is lost right after", async () => {
  serve({ ticket: ticketDetail() });
  server.use(
    http.post(`${API}/tickets/7/runs`, () => {
      server.use(
        http.get(`${API}/tickets/7`, () => HttpResponse.error()),
        http.get(`${API}/runs/:id`, () => HttpResponse.error()),
      );
      return HttpResponse.json({ run_id: RUN, status: "running" }, { status: 202 });
    }),
  );
  const user = open("/tickets/7");
  await user.click(await screen.findByRole("button", { name: "Start investigation" }));
  expect(await screen.findByText("A run is already in progress.")).toBeVisible();
  expect(screen.queryByText(/Nobody has investigated this ticket/)).not.toBeInTheDocument();
});

it("shows within seconds that a run which waited for a decision has finished", async () => {
  serve({
    ticket: ticketDetail({ runs: [run(RUN, "awaiting_approval")] }),
    run: runDetail(),
    proposal: proposalDetail(),
  });
  open("/tickets/7");
  await screen.findByText("This run has not sent a final reply.");
  serve({ run: runDetail({ status: "completed", response: "Your money is back." }) });
  expect(await screen.findByText("Your money is back.", {}, { timeout: 5_000 })).toBeVisible();
}, 10_000);

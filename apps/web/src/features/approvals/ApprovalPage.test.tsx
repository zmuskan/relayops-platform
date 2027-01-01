import { screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { beforeEach, expect, it, vi } from "vitest";

import type { ProposalDetail } from "../../api/types";
import {
  OTHER_RUN,
  proposal,
  proposalDetail,
  RUN,
  runDetail,
  system,
  ticketDetail,
  ticketSummary,
} from "../../test/data";
import { open } from "../../test/render";
import { API, serve, server } from "../../test/server";

let sent: unknown[];

/** The decision endpoint: answers as told, and keeps what it received. */
function decisionAnswers(answer: () => Response | Promise<Response>) {
  server.use(
    http.post(`${API}/proposals/5/decision`, async ({ request }) => {
      sent.push(await request.json());
      return answer();
    }),
  );
}

const accepted = () =>
  HttpResponse.json({ proposal_id: 5, status: "approved", run_resume: "scheduled" });

const approveButton = () => screen.findByRole("button", { name: /^Approve/ });
const rejectButton = () => screen.findByRole("button", { name: "Reject…" });
const confirmation = () => screen.findByRole("checkbox");

async function actAs(user: UserEvent, name: string) {
  const picker = await screen.findByLabelText("Decide as");
  await within(picker).findByRole("option", { name });
  await user.selectOptions(picker, name);
}

beforeEach(() => {
  sent = [];
  serve({ ticket: ticketDetail(), run: runDetail(), proposal: proposalDetail() });
  decisionAnswers(accepted);
});

it("shows the evidence, the policy basis and the demo warning", async () => {
  open("/approvals/5");
  expect(await screen.findByText("I sent 8,500.")).toBeVisible();
  expect(await screen.findByText(/the money left the account and has not come back/)).toBeVisible();
  expect(screen.getByText("Manual reversal proposal")).toBeVisible();
  expect(screen.getByText("Uncertain")).toBeVisible();
  expect(screen.getByText(/anyone who can open this page can decide as anyone/)).toBeVisible();
});

it("approves only after a person is chosen and the evidence is confirmed", async () => {
  const user = open("/approvals/5");
  expect(await approveButton()).toBeDisabled();
  await actAs(user, "Vikram Shah (agent)");
  expect(await approveButton()).toBeDisabled();
  await user.click(await confirmation());
  await user.type(screen.getByLabelText("Note (optional)"), "  Checked  ");
  await user.click(await approveButton());
  expect(await screen.findByText("The decision is recorded.")).toBeVisible();
  expect(sent).toEqual([{ staff_id: 2, decision: "approve", note: "Checked" }]);
});

it("sends one decision for a double click", async () => {
  decisionAnswers(async () => {
    await delay(50);
    return accepted();
  });
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  const button = await approveButton();
  // Two clicks inside one frame, before React can disable the button.
  button.click();
  button.click();
  expect(await screen.findByText("The decision is recorded.")).toBeVisible();
  expect(sent).toHaveLength(1);
  expect(await approveButton()).toBeDisabled();
});

it("asks before it rejects", async () => {
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await rejectButton());
  expect(screen.getByText(/Reject for good\?/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Go back" }));
  expect(sent).toEqual([]);
  await user.click(await rejectButton());
  await user.click(screen.getByRole("button", { name: "Yes, reject" }));
  await waitFor(() => {
    expect(sent).toEqual([{ staff_id: 2, decision: "reject", note: null }]);
  });
});

it("lets only a supervisor approve a high amount, and anyone reject it", async () => {
  serve({ proposal: proposalDetail({ proposal: proposal({ needs_supervisor: true }) }) });
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  expect(await approveButton()).toBeDisabled();
  expect(await rejectButton()).toBeEnabled();
  await actAs(user, "Anita Rao (supervisor)");
  expect(await approveButton()).toBeEnabled();
});

it("shows the server's refusal and records nothing", async () => {
  decisionAnswers(() => HttpResponse.json({ detail: "needs_supervisor" }, { status: 403 }));
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  await user.click(await approveButton());
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "This amount needs a supervisor. Nothing was recorded.",
  );
  expect(screen.queryByText("The decision is recorded.")).not.toBeInTheDocument();
});

it("stays shut after an unclear answer until the record was read", async () => {
  decisionAnswers(() => HttpResponse.error());
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  let reachable = false;
  server.use(
    http.get(`${API}/proposals/5`, () =>
      reachable ? HttpResponse.json(proposalDetail()) : HttpResponse.error(),
    ),
  );
  await user.click(await approveButton());
  const check = await screen.findByRole("button", { name: "Check the record" });
  expect(await approveButton()).toBeDisabled();
  expect(screen.getByText(/not known whether the decision was recorded/)).toBeVisible();
  reachable = true;
  await user.click(check);
  expect(await screen.findByText(/no decision is recorded\. You can decide again/)).toBeVisible();
  expect(await approveButton()).toBeDisabled(); // what was confirmed may have changed
  await user.click(await confirmation());
  expect(await approveButton()).toBeEnabled();
  expect(sent).toHaveLength(1);
});

it("shows the decision if an unclear answer hid a success", async () => {
  const decided: ProposalDetail = proposalDetail({
    proposal: proposal({ status: "approved" }),
    decision: {
      staff_id: 2,
      decision: "approve",
      note: null,
      decided_at: "2027-01-01T10:05:00Z",
    },
  });
  decisionAnswers(() => {
    serve({ proposal: decided });
    return new HttpResponse(null, { status: 500 });
  });
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  await user.click(await approveButton());
  expect(await screen.findByText(/Approved by Vikram Shah/)).toBeVisible();
  expect(screen.getByText("Not executed yet")).toBeVisible();
  expect(screen.queryByRole("button", { name: /^Approve/ })).not.toBeInTheDocument();
});

it("does not approve when the customer's messages could not be loaded", async () => {
  server.use(http.get(`${API}/tickets/:id`, () => new HttpResponse(null, { status: 404 })));
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  expect(await confirmation()).toBeDisabled();
  expect(await approveButton()).toBeDisabled();
});

it("closes an expired proposal by the real clock, not the policy clock", async () => {
  const past = new Date(Date.now() - 1_000).toISOString();
  serve({ proposal: proposalDetail({ proposal: proposal({ expires_at: past }) }) });
  const user = open("/approvals/5");
  await actAs(user, "Anita Rao (supervisor)");
  await user.click(await confirmation());
  expect(await approveButton()).toBeDisabled();
  expect(await rejectButton()).toBeDisabled();
  expect(screen.getByText("Overdue")).toBeVisible();
});

it("offers to continue a run only when its proposal is decided", async () => {
  serve({
    proposal: proposalDetail({
      proposal: proposal({ status: "rejected" }),
      decision: {
        staff_id: 1,
        decision: "reject",
        note: "No",
        decided_at: "2027-01-01T10:05:00Z",
      },
    }),
  });
  open("/approvals/5");
  expect(await screen.findByText(/Rejected by Anita Rao/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Retry the run" })).toBeEnabled();
});

it("never sends a decision later that was made without a network", async () => {
  decisionAnswers(() => HttpResponse.error());
  const onLine = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  window.dispatchEvent(new Event("offline"));
  await user.click(await approveButton());
  expect(await screen.findByText(/You can decide again/)).toBeVisible();
  expect(sent).toHaveLength(1);
  onLine.mockReturnValue(true);
  window.dispatchEvent(new Event("online"));
  await new Promise((resolve) => setTimeout(resolve, 100));
  expect(sent).toHaveLength(1);
});

it("shows every ticket that waits on the proposal, with its escalations", async () => {
  const escalation = (reason: "suspected_fraud" | "repeat_contact") => ({
    run_id: OTHER_RUN,
    reason,
    created_at: "2027-01-01T10:00:00Z",
  });
  server.use(
    http.get(`${API}/tickets/7`, () =>
      HttpResponse.json(ticketDetail({ escalations: [escalation("suspected_fraud")] })),
    ),
    http.get(`${API}/tickets/8`, () =>
      HttpResponse.json(
        ticketDetail({
          ticket: ticketSummary({ id: 8, ticket_code: "TKT-9001-4" }),
          messages: [
            { id: 2, sender: "customer", body: "Asking again.", sent_at: "2026-11-20T04:00:00Z" },
          ],
          escalations: [escalation("repeat_contact")],
        }),
      ),
    ),
  );
  const waiting = { status: "awaiting_approval" as const, failure_reason: null };
  serve({
    proposal: proposalDetail({
      runs: [
        { ...waiting, run_id: RUN, ticket_id: 7 },
        { ...waiting, run_id: OTHER_RUN, ticket_id: 8 },
      ],
    }),
  });
  open("/approvals/5");
  const second = await screen.findByRole("region", {
    name: "What the customer wrote in TKT-9001-4",
  });
  expect(within(second).getByText("Asking again.")).toBeVisible();
  expect(within(second).getByText("Customer has contacted us before about this")).toBeVisible();
  expect(screen.getByText("Suspected loss, theft or fraud")).toBeVisible();
});

it("says that an approved action was held back once its run has ended", async () => {
  serve({
    proposal: proposalDetail({
      proposal: proposal({ status: "approved" }),
      decision: {
        staff_id: 1,
        decision: "approve",
        note: null,
        decided_at: "2027-01-01T10:05:00Z",
      },
      runs: [{ run_id: RUN, ticket_id: 7, status: "escalated", failure_reason: null }],
    }),
  });
  open("/approvals/5");
  expect(await screen.findByText(/Held back: the run ended without executing it/)).toBeVisible();
  expect(screen.queryByText("Not executed yet")).not.toBeInTheDocument();
});

it("tells the slower of two people that their own decision was not recorded", async () => {
  decisionAnswers(() => {
    serve({
      proposal: proposalDetail({
        proposal: proposal({ status: "rejected" }),
        decision: {
          staff_id: 1,
          decision: "reject",
          note: null,
          decided_at: "2027-01-01T10:05:00Z",
        },
      }),
    });
    return HttpResponse.json({ detail: "not_pending" }, { status: 409 });
  });
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  await user.click(await approveButton());
  expect(await screen.findByText(/Rejected by Anita Rao/)).toBeVisible();
  expect(screen.getByRole("alert")).toHaveTextContent(/Your own decision was not recorded/);
});

it("does not offer a decision the server could not record", async () => {
  server.use(
    http.get(`${API}/system`, () =>
      HttpResponse.json({ ...system, agent_model_id: null, offline_stand_in: false }),
    ),
  );
  const user = open("/approvals/5");
  expect(await screen.findByText(/no decision can be recorded/)).toBeVisible();
  await user.click(await confirmation());
  expect(await approveButton()).toBeDisabled();
});

it("moves the focus to the safe button when it asks about a rejection", async () => {
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await rejectButton());
  expect(screen.getByRole("button", { name: "Go back" })).toHaveFocus();
});

it("asks for a new confirmation when a message arrives after the first", async () => {
  // The page reads the ticket again after a refused decision.
  decisionAnswers(() => {
    serve({
      ticket: ticketDetail({
        messages: [
          ...ticketDetail().messages,
          { id: 2, sender: "customer", body: "It was not me.", sent_at: "2026-11-20T05:00:00Z" },
        ],
      }),
    });
    return HttpResponse.json({ detail: "target_mismatch" }, { status: 409 });
  });
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  await user.click(await approveButton());
  expect(await screen.findByText("It was not me.")).toBeVisible();
  expect(await confirmation()).not.toBeChecked();
  expect(await approveButton()).toBeDisabled();
});

it("shows a refusal even while another record on the page is stuck loading", async () => {
  decisionAnswers(() => {
    serve({ proposal: proposalDetail({ proposal: proposal({ status: "rejected" }) }) });
    server.use(http.get(`${API}/tickets/7`, () => delay("infinite")));
    return HttpResponse.json({ detail: "not_pending" }, { status: 409 });
  });
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  await user.click(await approveButton());
  expect(await screen.findByText(/Your own decision was not recorded/)).toBeVisible();
});

it("asks for a new confirmation after any refused decision", async () => {
  decisionAnswers(() => HttpResponse.json({ detail: "needs_supervisor" }, { status: 403 }));
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  await user.click(await approveButton());
  expect(await screen.findByText(/This amount needs a supervisor/)).toBeVisible();
  expect(await confirmation()).not.toBeChecked();
});

it("asks for a new confirmation when the customer's identity status changes", async () => {
  const user = open("/approvals/5");
  await actAs(user, "Vikram Shah (agent)");
  await user.click(await confirmation());
  expect(await approveButton()).toBeEnabled();
  serve({ proposal: proposalDetail({ kyc_status: "rejected" }) });
  window.dispatchEvent(new Event("visibilitychange"));
  await waitFor(() => {
    expect(screen.getByRole("checkbox")).not.toBeChecked();
  });
  expect(await approveButton()).toBeDisabled();
});

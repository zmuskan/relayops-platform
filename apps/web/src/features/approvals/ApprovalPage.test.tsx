import { screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { beforeEach, expect, it } from "vitest";

import type { ProposalDetail } from "../../api/types";
import { proposal, proposalDetail, runDetail, ticketDetail } from "../../test/data";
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

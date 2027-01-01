import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

import type { ProposalDetail, RunDetail, TicketDetail } from "../api/types";
import { customer, policy, staff, system } from "./data";

export const API = "http://localhost:3000/api";

/** What every screen reads. A test adds the records it is about. */
export const server = setupServer(
  http.get(`${API}/system`, () => HttpResponse.json(system)),
  http.get(`${API}/staff`, () => HttpResponse.json({ staff })),
  http.get(`${API}/proposals`, () => HttpResponse.json({ proposals: [], total: 0 })),
  http.get(`${API}/evaluations`, () => HttpResponse.json({ evaluations: [] })),
  http.get(`${API}/tickets/:id/customer`, () => HttpResponse.json(customer)),
  http.get(`${API}/policies/:source/versions/:version`, () => HttpResponse.json(policy)),
);

export function serve(records: {
  ticket?: TicketDetail;
  run?: RunDetail;
  proposal?: ProposalDetail;
}) {
  const { ticket, run, proposal } = records;
  if (ticket) server.use(http.get(`${API}/tickets/:id`, () => HttpResponse.json(ticket)));
  if (run) server.use(http.get(`${API}/runs/:id`, () => HttpResponse.json(run)));
  if (proposal) server.use(http.get(`${API}/proposals/:id`, () => HttpResponse.json(proposal)));
}

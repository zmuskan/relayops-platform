import type { TicketQuery } from "../../api/queries";
import { PRIORITY, TICKET_STATUS, WORKFLOW } from "../../lib/labels";

export const PAGE_SIZE = 25;
export const CLASSIFICATION = {
  classified: "Classified",
  uncertain: "Uncertain",
  unclassified: "Not classified",
} as const;
export const SORT = {
  priority: "Priority",
  newest: "Newest first",
  oldest: "Oldest first",
} as const;

function pick<T extends string>(value: string | null, known: Record<T, unknown>): T | undefined {
  return value !== null && Object.hasOwn(known, value) ? (value as T) : undefined;
}

/** The address bar holds the filters, so a view can be shared. Unknown values are ignored. */
export function ticketQuery(params: URLSearchParams): TicketQuery & { offset: number } {
  const query: TicketQuery & { offset: number } = {
    sort: pick(params.get("sort"), SORT) ?? "priority",
    limit: PAGE_SIZE,
    offset: offsetOf(params),
  };
  const status = pick(params.get("status"), TICKET_STATUS);
  const workflow = pick(params.get("workflow"), WORKFLOW);
  const classification = pick(params.get("classification"), CLASSIFICATION);
  const priority = pick(params.get("priority"), PRIORITY);
  const assigned = params.get("assigned") ?? "";
  const search = (params.get("q") ?? "").trim().slice(0, 100);
  if (status) query.status = status;
  if (workflow) query.workflow = workflow;
  if (classification) query.classification = classification;
  if (priority) query.priority = priority;
  if (assigned === "nobody") query.unassigned = true;
  else if (/^[1-9]\d{0,14}$/.test(assigned)) query.assigned_to = Number(assigned);
  if (search) query.q = search;
  return query;
}

export function offsetOf(params: URLSearchParams): number {
  const offset = params.get("offset") ?? "";
  return /^\d{1,9}$/.test(offset) ? Number(offset) : 0;
}

/** A new filter starts at the first page again. */
export function withParam(params: URLSearchParams, name: string, value: string): URLSearchParams {
  const next = new URLSearchParams(params);
  if (value === "") next.delete(name);
  else next.set(name, value);
  if (name !== "offset") next.delete("offset");
  return next;
}

import {
  keepPreviousData,
  QueryClient,
  queryOptions,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { client, unwrap } from "./client";
import { ApiError } from "./errors";
import type { paths } from "./schema";
import type { RunStatus, TicketDetail } from "./types";

export type TicketQuery = NonNullable<paths["/tickets"]["get"]["parameters"]["query"]>;
export type RunQuery = NonNullable<paths["/runs"]["get"]["parameters"]["query"]>;
export type ProposalQuery = NonNullable<paths["/proposals"]["get"]["parameters"]["query"]>;

const WORKING_MS = 1_500;
// Once somebody decides, a waiting run finishes within seconds, and no page knows that first.
const WAITING_MS = 3_000;
const QUEUE_MS = 15_000;
const RECOVER_MS = 5_000;

/**
 * Reads are tried once more unless the server refused them. Writes are never repeated.
 *
 * `networkMode`: by default a write made while the browser is offline waits and is sent when the
 * network returns. An approval must be sent now or fail now, never hours later.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        networkMode: "always",
        retry: (failures, error) =>
          failures < 1 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
        retryDelay: 800,
        staleTime: 2_000,
      },
      mutations: { networkMode: "always", retry: false },
    },
  });
}

/** How soon to ask again. Polling also stops while the browser tab is hidden. */
export function pollEvery(status: RunStatus | undefined): number | false {
  if (status === "running") return WORKING_MS;
  return status === "awaiting_approval" ? WAITING_MS : false;
}

/** Every screen needs these two, so they come back by themselves after an outage. */
const untilLoaded = (query: { state: { data: unknown; error: unknown } }): number | false =>
  query.state.data === undefined && query.state.error !== null ? RECOVER_MS : false;

export function useSystem() {
  return useQuery({
    queryKey: ["system"],
    queryFn: ({ signal }) => unwrap(client.GET("/system", { signal })),
    staleTime: 60_000,
    refetchInterval: untilLoaded,
  });
}

export function useStaff() {
  return useQuery({
    queryKey: ["staff"],
    queryFn: ({ signal }) => unwrap(client.GET("/staff", { signal })),
    staleTime: Infinity,
    refetchInterval: untilLoaded,
  });
}

export function useTickets(query: TicketQuery) {
  return useQuery({
    queryKey: ["tickets", query],
    queryFn: ({ signal }) => unwrap(client.GET("/tickets", { params: { query }, signal })),
    placeholderData: keepPreviousData,
  });
}

const ticketOptions = (id: number) =>
  queryOptions({
    queryKey: ["ticket", id],
    queryFn: ({ signal }) =>
      unwrap(client.GET("/tickets/{ticket_id}", { params: { path: { ticket_id: id } }, signal })),
    refetchInterval: (query) => pollEvery(query.state.data?.runs[0]?.status),
  });

export const useTicket = (id: number) => useQuery(ticketOptions(id));

/** Several tickets in the order of their ids in `ids`. */
export const useTicketsById = (ids: number[]) => useQueries({ queries: ids.map(ticketOptions) });

/** `version` changes when a run may have changed the customer's records. */
export function useCustomer(ticketId: number, version: string) {
  return useQuery({
    queryKey: ["customer", ticketId, version],
    queryFn: ({ signal }) =>
      unwrap(
        client.GET("/tickets/{ticket_id}/customer", {
          params: { path: { ticket_id: ticketId } },
          signal,
        }),
      ),
    // Only this ticket's own earlier answer may stand in: never another customer's.
    placeholderData: (previous, query) => (query?.queryKey[1] === ticketId ? previous : undefined),
  });
}

export function useRun(id: string | undefined) {
  return useQuery({
    queryKey: ["run", id],
    queryFn: ({ signal }) =>
      unwrap(client.GET("/runs/{run_id}", { params: { path: { run_id: id ?? "" } }, signal })),
    enabled: id !== undefined,
    refetchInterval: (query) => pollEvery(query.state.data?.status),
  });
}

export function useRuns(query: RunQuery) {
  return useQuery({
    queryKey: ["runs", query],
    queryFn: ({ signal }) => unwrap(client.GET("/runs", { params: { query }, signal })),
    placeholderData: keepPreviousData,
  });
}

export function useSummary(since: string | undefined) {
  return useQuery({
    queryKey: ["summary", since],
    queryFn: ({ signal }) =>
      unwrap(
        client.GET("/operations/summary", {
          params: { query: since === undefined ? {} : { since } },
          signal,
        }),
      ),
  });
}

export function useProposals(query: ProposalQuery) {
  return useQuery({
    queryKey: ["proposals", query],
    queryFn: ({ signal }) => unwrap(client.GET("/proposals", { params: { query }, signal })),
    placeholderData: keepPreviousData,
    refetchInterval: query.status === "pending_approval" ? QUEUE_MS : false,
  });
}

export function useProposal(id: number | undefined) {
  return useQuery({
    queryKey: ["proposal", id],
    queryFn: ({ signal }) =>
      unwrap(
        client.GET("/proposals/{proposal_id}", {
          params: { path: { proposal_id: id ?? 0 } },
          signal,
        }),
      ),
    enabled: id !== undefined,
    refetchInterval: (query) => {
      const waiting = query.state.data?.runs.map((run) => run.status) ?? [];
      const open = (["running", "awaiting_approval"] as const).find((s) => waiting.includes(s));
      return pollEvery(open);
    },
  });
}

export function usePolicy(sourceId: string, version: number, enabled: boolean) {
  return useQuery({
    queryKey: ["policy", sourceId, version],
    queryFn: ({ signal }) =>
      unwrap(
        client.GET("/policies/{source_id}/versions/{version}", {
          params: { path: { source_id: sourceId, version } },
          signal,
        }),
      ),
    enabled,
    staleTime: Infinity,
  });
}

export function useEvaluations() {
  return useQuery({
    queryKey: ["evaluations"],
    queryFn: ({ signal }) => unwrap(client.GET("/evaluations", { signal })),
    staleTime: 60_000,
  });
}

/** After any write, everything that can show its effect is read again. */
function useRefreshAll() {
  const queries = useQueryClient();
  return () =>
    queries.invalidateQueries({
      predicate: ({ queryKey }) =>
        !["staff", "system", "policy", "evaluations"].includes(String(queryKey[0])),
    });
}

export function useStartRun(ticketId: number) {
  const queries = useQueryClient();
  const refresh = useRefreshAll();
  return useMutation({
    mutationFn: () =>
      unwrap(
        client.POST("/tickets/{ticket_id}/runs", { params: { path: { ticket_id: ticketId } } }),
      ),
    // Shown at once: if the server is lost now, the page must not claim that nothing was started.
    onSuccess: ({ run_id, status }) => {
      const run = {
        run_id,
        status,
        started_at: new Date().toISOString(),
        finished_at: null,
        failure_reason: null,
      };
      queries.setQueryData<TicketDetail>(
        ["ticket", ticketId],
        (known) => known && { ...known, runs: [run, ...known.runs] },
      );
    },
    onSettled: refresh,
  });
}

export function useResumeRun() {
  const refresh = useRefreshAll();
  return useMutation({
    mutationFn: (runId: string) =>
      unwrap(client.POST("/runs/{run_id}/resume", { params: { path: { run_id: runId } } })),
    onSettled: refresh,
  });
}

export function useAssign(ticketId: number) {
  const refresh = useRefreshAll();
  return useMutation({
    mutationFn: (body: { staff_id: number | null; changed_by: number }) =>
      unwrap(
        client.PUT("/tickets/{ticket_id}/assignment", {
          params: { path: { ticket_id: ticketId } },
          body,
        }),
      ),
    onSettled: refresh,
  });
}

export interface DecisionInput {
  staff_id: number;
  decision: "approve" | "reject";
  note: string | null;
}

export function useDecide(proposalId: number) {
  const refresh = useRefreshAll();
  return useMutation({
    mutationFn: (body: DecisionInput) =>
      unwrap(
        client.POST("/proposals/{proposal_id}/decision", {
          params: { path: { proposal_id: proposalId } },
          body,
        }),
      ),
    // Not awaited: one slow record must not hold back what became of the decision.
    onSettled: () => {
      void refresh();
    },
  });
}

export type Decide = ReturnType<typeof useDecide>;

/** Answers of the API for tests. The types come from its schema, so they cannot drift from it. */
import type {
  CustomerContext,
  OperationsSummary,
  PolicyDocument,
  Proposal,
  ProposalDetail,
  RunDetail,
  StaffMember,
  SystemInfo,
  TicketDetail,
  TicketSummary,
  TimelineEvent,
  ToolCall,
} from "../api/types";

export const RUN = "11111111-1111-4111-8111-111111111111";
export const OTHER_RUN = "22222222-2222-4222-8222-222222222222";

export const staff: StaffMember[] = [
  { id: 1, staff_code: "STF-1", full_name: "Anita Rao", role: "supervisor" },
  { id: 2, staff_code: "STF-2", full_name: "Vikram Shah", role: "agent" },
];

export const system: SystemInfo = {
  policy_now: "2026-11-20T04:30:00Z",
  policy_clock_fixed: true,
  agent_model_id: "offline-rules",
  offline_stand_in: true,
  classifier_loaded: true,
};

export const customer: CustomerContext = {
  customer_code: "CUST-9001",
  full_name: "Asha Menon",
  kyc_status: "verified",
  accounts: [],
  cards: [],
  transactions: [],
  linked_transaction_id: null,
  other_tickets: [],
};

export const policy: PolicyDocument = {
  source_id: "POL-FAILED-TRANSFER",
  version: 1,
  title: "Failed transfers",
  effective_date: "2026-01-01",
  superseded_by_version: null,
  sections: [{ section: "Manual reversal proposal", text: "Staff may propose a reversal." }],
};

export function ticketSummary(changes: Partial<TicketSummary> = {}): TicketSummary {
  return {
    id: 7,
    ticket_code: "TKT-9001-3",
    customer_id: 1,
    customer_code: "CUST-9001",
    customer_name: "Asha Menon",
    status: "open",
    subject: "Money deducted",
    opened_at: "2026-11-20T03:45:00Z",
    intent: null,
    workflow: null,
    intent_confidence: null,
    classification: "unclassified",
    priority: "unassessed",
    priority_reason: "not_assessed",
    assigned_to: null,
    first_response_due_at: null,
    resolution_due_at: null,
    last_run_id: null,
    last_run_status: null,
    ...changes,
  };
}

export function ticketDetail(changes: Partial<TicketDetail> = {}): TicketDetail {
  return {
    ticket: ticketSummary(),
    messages: [
      { id: 1, sender: "customer", body: "I sent 8,500.", sent_at: "2026-11-20T03:45:00Z" },
    ],
    runs: [],
    escalations: [],
    ...changes,
  };
}

const AT = "2027-01-01T10:00:00Z";

export const node = (event: string, detail: Record<string, unknown> = {}): TimelineEvent => ({
  kind: "node",
  at: AT,
  detail: { event, ...detail },
});

export const tool = (changes: Partial<ToolCall> = {}): TimelineEvent => ({
  kind: "tool",
  at: AT,
  detail: {
    stage: "investigate",
    tool: "get_transfer_details",
    input: {},
    output: { ok: true },
    allowed: true,
    error: null,
    duration_ms: 12,
    ...changes,
  },
});

export const chunk = (section: string): TimelineEvent => ({
  kind: "chunk",
  at: AT,
  detail: { source_id: "POL-FAILED-TRANSFER", version: 1, section, score: 1.5 },
});

export const timeline: TimelineEvent[] = [
  node("run.started", { model: "offline-rules" }),
  node("node.understand.completed", { fields: { amount_paise: 850_000 }, duration_ms: 4 }),
  node("node.classify.completed", {
    intent: "transaction_charged_twice",
    workflow: "duplicate_charge",
    intent_confidence: 0.349,
    uncertain: true,
  }),
  node("node.retrieve.completed", { sufficient: true }),
  chunk("Manual reversal proposal"),
  tool(),
  node("node.investigate.completed", { tool_calls: 1 }),
  node("node.validate.completed", {
    rule: "reversal_due",
    outcome: "propose",
    action_type: "reversal",
    escalation_reasons: ["low_confidence"],
    missing_information: [],
    policy_basis: [
      { source_id: "POL-FAILED-TRANSFER", version: 1, section: "Manual reversal proposal" },
    ],
  }),
  node("node.propose.completed", { proposal_id: 5 }),
];

export function runDetail(changes: Partial<RunDetail> = {}): RunDetail {
  return {
    run_id: RUN,
    ticket_id: 7,
    status: "awaiting_approval",
    timeline,
    response: null,
    proposal_id: 5,
    citations: [],
    failure_reason: null,
    model_id: "offline-rules",
    started_at: AT,
    finished_at: null,
    input_tokens: 0,
    output_tokens: 0,
    cost_usd_micros: 0,
    cost_known: true,
    ...changes,
  };
}

export function proposal(changes: Partial<Proposal> = {}): Proposal {
  return {
    id: 5,
    run_id: RUN,
    ticket_id: 7,
    ticket_code: "TKT-9001-3",
    customer_code: "CUST-9001",
    customer_name: "Asha Menon",
    action_type: "reversal",
    transaction_id: 3,
    card_id: null,
    amount_paise: 850_000,
    needs_supervisor: false,
    status: "pending_approval",
    created_at: AT,
    expires_at: new Date(Date.now() + 3_600_000).toISOString(),
    executed_at: null,
    ...changes,
  };
}

export function proposalDetail(changes: Partial<ProposalDetail> = {}): ProposalDetail {
  return {
    proposal: proposal(),
    kyc_status: "verified",
    transaction: null,
    card: null,
    decision: null,
    execution_result: null,
    runs: [{ run_id: RUN, status: "awaiting_approval", failure_reason: null }],
    ...changes,
  };
}

const unmeasured = { samples: 0, p50_ms: null, p95_ms: null };
export const emptySummary: OperationsSummary = {
  since: null,
  total_runs: 0,
  runs_by_status: {},
  runs_by_failure: {},
  runs_by_day: [],
  step_time: unmeasured,
  decision_wait: unmeasured,
  tools: [],
  steps: [],
  models: [],
  proposals_by_status: {},
  escalations_by_reason: {},
};

import type { ProposalStatus, RunStatus, TicketStatus, TicketSummary } from "../api/types";

export type Tone = "neutral" | "good" | "wait" | "bad" | "info";
interface Label {
  text: string;
  tone: Tone;
}

export const TICKET_STATUS: Record<TicketStatus, Label> = {
  open: { text: "Open", tone: "info" },
  investigating: { text: "Investigating", tone: "info" },
  awaiting_approval: { text: "Awaiting approval", tone: "wait" },
  awaiting_customer: { text: "Awaiting customer", tone: "neutral" },
  escalated: { text: "Escalated", tone: "bad" },
  resolved: { text: "Resolved", tone: "good" },
};

export const RUN_STATUS: Record<RunStatus, Label> = {
  running: { text: "Running", tone: "info" },
  awaiting_approval: { text: "Awaiting approval", tone: "wait" },
  completed: { text: "Completed", tone: "good" },
  escalated: { text: "Escalated", tone: "bad" },
  failed: { text: "Failed", tone: "bad" },
};

export const PROPOSAL_STATUS: Record<ProposalStatus, Label> = {
  pending_approval: { text: "Needs a decision", tone: "wait" },
  approved: { text: "Approved, not executed", tone: "wait" },
  rejected: { text: "Rejected", tone: "bad" },
  expired: { text: "Expired", tone: "neutral" },
  executed: { text: "Executed", tone: "good" },
};

export const PRIORITY: Record<NonNullable<TicketSummary["priority"]>, Label> = {
  high: { text: "High", tone: "bad" },
  medium: { text: "Medium", tone: "wait" },
  unassessed: { text: "Not yet assessed", tone: "neutral" },
  normal: { text: "Normal", tone: "neutral" },
};

export const PRIORITY_REASON: Record<NonNullable<TicketSummary["priority_reason"]>, string> = {
  suspected_fraud: "Escalated for suspected fraud",
  high_amount: "Escalated for an amount of ₹1,00,000 or more",
  awaiting_approval: "A proposal needs a decision",
  escalated: "Escalated to a person",
  not_assessed: "No investigation has finished yet",
  nothing_flagged: "Investigated, nothing flagged",
};

export const WORKFLOW: Record<NonNullable<TicketSummary["workflow"]>, string> = {
  failed_transfer: "Failed transfer",
  pending_transfer: "Pending transfer",
  duplicate_charge: "Duplicate charge",
  card_problem: "Card problem",
  refund: "Refund",
  verification: "Verification",
  dispute: "Dispute",
  other: "Other",
};

export const ACTION: Record<string, string> = {
  reversal: "Reverse a failed transfer",
  refund: "Refund a duplicate charge",
  card_unblock: "Unblock a card",
};

const ESCALATION: Record<string, string> = {
  repeat_contact: "Customer has contacted us before about this",
  high_amount: "Amount is ₹1,00,000 or more",
  incomplete_evidence: "Evidence is incomplete",
  low_confidence: "Classifier was not sure what the ticket is about",
  rejected_proposal: "A proposal for this was rejected",
  expired_proposal: "A proposal for this expired",
  action_refused: "The database refused the action",
  transfer_overdue: "Transfer is overdue",
  suspected_fraud: "Suspected loss, theft or fraud",
  dispute_review: "Dispute needs a person's review",
};

const FAILURE: Record<string, string> = {
  model_unavailable: "The language model did not answer",
  classifier_unavailable: "No intent classifier is loaded",
  execution_unconfirmed: "It is not confirmed that the action was carried out",
  policy_outdated: "A policy changed and the rules have not been updated",
  checkpoint_missing: "The saved state of this run is missing",
  database_unavailable: "The database could not be reached",
  tool_server_failed: "The tool server failed",
  retrieval_unavailable: "The policy search failed",
  process_restart: "The server restarted during the run",
  internal_error: "An unexpected error stopped the run",
};

/** Each row of the rule tables, as a sentence. */
const RULE: Record<string, string> = {
  suspected_fraud: "The ticket or the card points to loss, theft or fraud.",
  ask_details: "The ticket does not say enough to find a transaction.",
  ask_which_transaction: "Several transactions fit what the customer says.",
  ask_which_card: "More than one card is blocked for wrong PIN attempts.",
  ask_card_confirmation: "The customer has not confirmed having the card and entering a wrong PIN.",
  card_not_confirmed:
    "The customer was asked about the card and answered something else than the confirmation.",
  ask_verification: "The customer's identity must be verified first.",
  evidence_gap: "The investigation did not confirm what the decision depends on.",
  no_match: "No transaction fits the details in the ticket.",
  many_duplicates: "Three or more equal charges: a person must look.",
  not_covered: "No policy covers a transaction in this state.",
  closed_proposal: "An earlier proposal for this was rejected or expired.",
  already_returned: "The money has already been returned.",
  no_debit: "The transfer failed and no money left the account.",
  reversal_wait: "The transfer failed, and the automatic return is still within its time.",
  reversal_overdue: "The automatic return is overdue.",
  reversal_due: "The transfer failed, the money left the account and has not come back.",
  refund_due: "The same charge was made twice within ten minutes.",
  unblock_due: "The card is blocked only because of wrong PIN attempts.",
  pending_wait: "The transfer is pending, within its normal time.",
  pending_overdue: "The transfer has been pending for too long.",
  dispute_review: "The payment can still be disputed.",
  dispute_too_late: "The payment is too old to dispute.",
  completed: "The transaction was completed.",
  policy_answer: "The question is about a policy.",
  no_policy: "The policies do not cover this question.",
};

const OUTCOME: Record<string, string> = {
  no_action: "No action needed",
  ask_customer: "Ask the customer",
  propose: "Propose an action",
  escalate_only: "Escalate to a person",
};

const MISSING: Record<string, string> = {
  transaction_details: "amount, date or reference of the transaction",
  which_transaction: "which transaction is meant",
  which_card: "which card is meant",
  card_confirmation: "whether the customer has the card and entered a wrong PIN",
  verification: "identity verification",
};

/** Unknown codes are shown as they are, not hidden. */
export function words(code: string): string {
  const text = code.replace(/[_?]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}
const lookup = (table: Record<string, string>) => (code: string) => table[code] ?? words(code);

export const escalationText = lookup(ESCALATION);
export const failureText = lookup(FAILURE);
export const ruleText = lookup(RULE);
export const outcomeText = lookup(OUTCOME);
export const missingText = lookup(MISSING);
export const actionText = lookup(ACTION);

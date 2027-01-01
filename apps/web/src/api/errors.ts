/** Why a request did not work. `status` 0 means that no answer arrived. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string) {
    super(messageFor(status, code));
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }

  /** The server may or may not have done what was asked: look at the record before repeating. */
  get outcomeUnknown(): boolean {
    return this.status === 0 || this.status >= 500;
  }
}

/** The API's fixed codes in plain words. Anything else falls back to its status. */
const MESSAGES: Record<string, string> = {
  needs_supervisor: "This amount needs a supervisor. Nothing was recorded.",
  proposal_expired: "The proposal expired before this decision. Nothing was recorded.",
  not_pending: "Someone has already decided this proposal. Nothing more was recorded.",
  hash_mismatch: "The record changed after the proposal was made, so it cannot be approved.",
  kyc_not_verified: "The customer's identity is not verified, so this cannot be approved.",
  target_mismatch: "The record no longer fits this action, so it cannot be approved.",
  account_closed: "The account is closed, so this cannot be approved.",
  not_unblockable: "The card is no longer blocked for wrong PIN attempts.",
  already_reversed: "The money has already been returned.",
  cross_site_request: "The request came from another site and was refused.",
  staff_not_found: "That staff member does not exist.",
  "no language model is configured":
    "The agent is switched off: the server has no language model configured.",
  "the ticket already has an active run": "This ticket already has a run in progress.",
  "the run is not waiting for approval": "This run has already moved on.",
  "the proposal has not been decided": "The proposal has not been decided yet.",
};

function messageFor(status: number, code: string): string {
  const known = MESSAGES[code];
  if (known !== undefined) return known;
  if (status === 0) return "The server did not answer. Check that the API is running.";
  if (status === 404) return "This record does not exist.";
  if (status === 422) return "The server did not accept these values.";
  // The development proxy answers 500 or 502 when nothing listens behind it.
  if (status >= 500) return "The server had a problem. Try again in a moment.";
  return `The request was refused (${status}).`;
}

/** The `detail` of an error body, or an empty string for validation lists and other shapes. */
export function codeOf(body: unknown): string {
  if (typeof body !== "object" || body === null || !("detail" in body)) return "";
  return typeof body.detail === "string" ? body.detail : "";
}

export function describeError(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong in this page.";
}

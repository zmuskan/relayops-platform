import { useRef, useState } from "react";

import { ApiError, describeError } from "../../api/errors";
import { useSystem } from "../../api/queries";
import type { Decide, DecisionInput } from "../../api/queries";
import type { Proposal } from "../../api/types";
import { timeLeft } from "../../lib/format";
import { actionText } from "../../lib/labels";
import { useNow } from "../../lib/useNow";
import { StaffPicker, useIdentity } from "../staff/identity";

/** The button that was pressed has gone: start on the safe one of its replacements. */
const focusOnArrival = (button: HTMLButtonElement | null) => button?.focus();

/** After an unclear answer the form stays shut until the record was read again. */
type Check = "none" | "reading" | "failed" | "done";

/**
 * Records one human decision. Everything it checks is a convenience: the server and the
 * database decide again, and accept one decision for each proposal.
 *
 * `evidence` identifies what the page shows, and is null until all of it has loaded. Whoever
 * ticked the box confirmed exactly that: a new message or ticket opens the question again.
 * `decide` lives in the page: if someone else was faster, this form is gone before its answer.
 * `reload` resolves to whether the proposal could be read again.
 */
export function DecisionForm({
  proposal,
  evidence,
  decide,
  reload,
}: {
  proposal: Proposal;
  evidence: string | null;
  decide: Decide;
  reload: () => Promise<boolean>;
}) {
  const { current } = useIdentity();
  const system = useSystem();
  const sending = useRef(false); // closes the gap before React has disabled the buttons
  const [confirmed, setConfirmed] = useState<string | null>(null);
  const read = evidence !== null && confirmed === evidence;
  const [note, setNote] = useState("");
  const [rejecting, setRejecting] = useState(false);
  const [check, setCheck] = useState<Check>("none");
  const overdue = timeLeft(proposal.expires_at, useNow()) === null;
  const supervisorMissing = proposal.needs_supervisor && current?.role !== "supervisor";
  // Without the agent the server records nothing, because no run could act on the decision.
  const off = system.data !== undefined && system.data.agent_model_id === null;
  const locked =
    off || decide.isPending || decide.isSuccess || check === "reading" || check === "failed";

  const readAgain = async () => {
    setCheck("reading");
    setCheck((await reload()) ? "done" : "failed");
  };

  const send = async (decision: DecisionInput["decision"]) => {
    if (sending.current || !current) return;
    sending.current = true;
    setCheck("none");
    try {
      await decide.mutateAsync({ staff_id: current.id, decision, note: note.trim() || null });
    } catch (error) {
      setRejecting(false);
      setConfirmed(null); // after any failed decision: look again
      if (!(error instanceof ApiError) || error.outcomeUnknown) await readAgain();
    } finally {
      sending.current = false;
    }
  };

  return (
    <form
      className="decision"
      onSubmit={(event) => {
        event.preventDefault();
      }}
    >
      <p className="notice notice-wait">
        <span>
          <strong>Demo shortcut:</strong> there is no login. You choose who you are, and anyone who
          can open this page can decide as anyone.
        </span>
      </p>
      <fieldset disabled={locked}>
        <legend className="visually-hidden">Decision</legend>
        <StaffPicker id="decide-as" label="Decide as" />
        {proposal.needs_supervisor && (
          <p className={supervisorMissing ? "text-bad" : undefined}>
            This amount is ₹50,000 or more: only a supervisor can approve it.
          </p>
        )}
        <div className="field">
          <label htmlFor="note">Note (optional)</label>
          <textarea
            id="note"
            rows={2}
            maxLength={1000}
            value={note}
            onChange={(event) => {
              setNote(event.target.value);
            }}
          />
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={read}
            disabled={evidence === null}
            onChange={(event) => {
              setConfirmed(event.target.checked ? evidence : null);
            }}
          />
          <span>
            I have read the customer&apos;s messages and the record. Nothing suggests loss, theft or
            someone else using the account.
          </span>
        </label>
        {proposal.action_type === "card_unblock" && (
          <p>
            Any message the customer has sent since this was proposed, or sends before it is carried
            out, keeps the card blocked. A person then has to take over.
          </p>
        )}
        {rejecting ? (
          <div className="confirm">
            <p>
              Reject for good? The agent will not be able to propose this action for this record
              again.
            </p>
            <div className="buttons">
              <button type="button" className="danger" onClick={() => void send("reject")}>
                Yes, reject
              </button>
              <button
                type="button"
                ref={focusOnArrival}
                onClick={() => {
                  setRejecting(false);
                }}
              >
                Go back
              </button>
            </div>
          </div>
        ) : (
          <div className="buttons">
            <button
              type="button"
              className="primary"
              disabled={!current || !read || supervisorMissing || overdue}
              onClick={() => void send("approve")}
            >
              Approve: {actionText(proposal.action_type).toLowerCase()}
            </button>
            <button
              type="button"
              disabled={!current || overdue}
              onClick={() => {
                setRejecting(true);
              }}
            >
              Reject…
            </button>
          </div>
        )}
      </fieldset>
      <div role="status">
        {off && <p>The agent is switched off on this server, so no decision can be recorded.</p>}
        {decide.isPending && <p>Recording the decision…</p>}
        {decide.isSuccess && <p>The decision is recorded.</p>}
        {evidence === null && <p>Approving needs the messages and the finding on this page.</p>}
        {overdue && <p>This proposal has expired and can no longer be decided.</p>}
      </div>
      {decide.error && (
        <div className="notice notice-bad" role="alert">
          <span>
            {describeError(decide.error)}{" "}
            {check === "reading" && "Checking whether the decision was recorded…"}
            {check === "failed" &&
              "It is not known whether the decision was recorded. The form stays closed until the record can be read."}
            {check === "done" &&
              "The record was read again: no decision is recorded. You can decide again."}
          </span>
          {check === "failed" && (
            <button type="button" onClick={() => void readAgain()}>
              Check the record
            </button>
          )}
        </div>
      )}
    </form>
  );
}

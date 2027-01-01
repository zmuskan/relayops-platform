import { PolicyList } from "../../components/Policy";
import { Badge, Facts } from "../../components/ui";
import { percent } from "../../lib/format";
import {
  actionText,
  escalationText,
  missingText,
  outcomeText,
  ruleText,
  words,
} from "../../lib/labels";
import { classificationOf, decisionOf } from "../../lib/timeline";
import type { Step } from "../../lib/timeline";

export function ClassificationText({ steps }: { steps: Step[] }) {
  const found = classificationOf(steps);
  if (!found) return <span className="muted">Not classified in this run</span>;
  const confidence = found.confidence === null ? "" : ` (${percent(found.confidence)})`;
  if (!found.uncertain) return <>{words(found.intent) + confidence}</>;
  return (
    <>
      <Badge tone="wait">Uncertain</Badge> Best guess {words(found.intent).toLowerCase()}
      {confidence}. The guess was ignored; the bank&apos;s records decided.
    </>
  );
}

/** What the run concluded and why. Shown to whoever works on the ticket or approves. */
export function Finding({ steps }: { steps: Step[] }) {
  const decision = decisionOf(steps);
  if (!decision) {
    return (
      <Facts
        items={[
          ["Classification", <ClassificationText key="c" steps={steps} />],
          [
            "Decision",
            <span key="d" className="muted">
              The rules have not been applied
            </span>,
          ],
        ]}
      />
    );
  }
  const { escalations, missing, basis } = decision;
  return (
    <>
      <Facts
        items={[
          ["Classification", <ClassificationText key="c" steps={steps} />],
          ["Finding", ruleText(decision.rule)],
          [
            "Decision",
            <strong key="d">
              {outcomeText(decision.outcome)}
              {decision.actionType && `: ${actionText(decision.actionType).toLowerCase()}`}
            </strong>,
          ],
          ...(missing.length > 0
            ? [["Still needed", missing.map(missingText).join(", ")] as [string, string]]
            : []),
          [
            "Escalated for",
            escalations.length === 0 ? (
              "Nothing"
            ) : (
              <ul key="e" className="plain">
                {escalations.map((reason) => (
                  <li key={reason}>{escalationText(reason)}</li>
                ))}
              </ul>
            ),
          ],
        ]}
      />
      {basis.length > 0 && (
        <>
          <h3>Policy basis</h3>
          <PolicyList citations={basis} />
        </>
      )}
      <p className="muted small">Decided by fixed rules in code, not by a language model.</p>
    </>
  );
}

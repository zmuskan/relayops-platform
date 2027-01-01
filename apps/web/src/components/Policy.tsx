import { useState } from "react";

import { usePolicy } from "../api/queries";
import type { Citation } from "../api/types";
import { day } from "../lib/format";
import { Badge, Empty, Loaded } from "./ui";

/** One policy section. Its text is fetched when it is opened. */
export function PolicySection({
  citation,
  score,
  startOpen = false,
}: {
  citation: Citation;
  score?: number;
  startOpen?: boolean;
}) {
  const [open, setOpen] = useState(startOpen);
  const policy = usePolicy(citation.source_id, citation.version, open);
  return (
    <details
      className="policy"
      open={open}
      onToggle={(event) => {
        setOpen(event.currentTarget.open);
      }}
    >
      <summary>
        <span className="code">
          {citation.source_id} v{citation.version}
        </span>{" "}
        {citation.section}
        {score !== undefined && <span className="muted"> · rank score {score.toFixed(2)}</span>}
      </summary>
      {open && (
        <Loaded query={policy} what="policy text">
          {(document) => {
            const section = document.sections.find((s) => s.section === citation.section);
            return (
              <div className="policy-text">
                <p className="muted">
                  {document.title}, in force since {day(document.effective_date)}{" "}
                  {document.superseded_by_version != null && (
                    <Badge tone="bad">Replaced by v{document.superseded_by_version}</Badge>
                  )}
                </p>
                {section ? (
                  <p className="prewrap">{section.text}</p>
                ) : (
                  <Empty>This version of the policy has no section with this name.</Empty>
                )}
              </div>
            );
          }}
        </Loaded>
      )}
    </details>
  );
}

export function PolicyList({ citations }: { citations: Citation[] }) {
  return (
    <ul className="plain">
      {citations.map((c) => (
        <li key={`${c.source_id}-${c.version}-${c.section}`}>
          <PolicySection citation={c} />
        </li>
      ))}
    </ul>
  );
}

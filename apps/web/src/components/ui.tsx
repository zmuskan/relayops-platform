import type { ReactNode } from "react";
import { useEffect, useId } from "react";

import { ApiError, describeError } from "../api/errors";
import type { Tone } from "../lib/labels";

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function PageHeader({
  title,
  lead,
  actions,
}: {
  title: string;
  lead?: ReactNode;
  actions?: ReactNode;
}) {
  useEffect(() => {
    document.title = `${title} – RelayOps`;
  }, [title]);
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {lead !== undefined && <p className="lead">{lead}</p>}
      </div>
      {actions}
    </header>
  );
}

export function Panel({
  title,
  aside,
  children,
}: {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section className="panel" aria-labelledby={id}>
      <header className="panel-header">
        <h2 id={id}>{title}</h2>
        {aside}
      </header>
      {children}
    </section>
  );
}

export function Loading({ what }: { what: string }) {
  return (
    <p className="state" role="status">
      Loading {what}…
    </p>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="state">{children}</p>;
}

const isMissing = (error: unknown) => error instanceof ApiError && error.status === 404;

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <div className="state state-error" role="alert">
      <p>{describeError(error)}</p>
      {retry && !isMissing(error) && (
        <button type="button" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}

/** What a screen needs from a query; kept small so that any query fits. */
interface Loadable<T> {
  data: T | undefined;
  error: Error | null;
  refetch: () => unknown;
}

/**
 * Loading, failure and content of one query. If a refresh fails, the last answer stays on
 * screen with a warning: an old record marked as old is more useful than none.
 */
export function Loaded<T>({
  query,
  what,
  children,
}: {
  query: Loadable<T>;
  what: string;
  children: (data: T) => ReactNode;
}) {
  const retry = () => void query.refetch();
  if (query.data === undefined) {
    return query.error ? <Failure error={query.error} retry={retry} /> : <Loading what={what} />;
  }
  return (
    <>
      {query.error && (
        <div className="notice notice-bad" role="alert">
          <span>This may be out of date. {describeError(query.error)}</span>
          <button type="button" onClick={retry}>
            Try again
          </button>
        </div>
      )}
      {children(query.data)}
    </>
  );
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="facts">
      {items.map(([name, value]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Pager({
  total,
  offset,
  size,
  onMove,
}: {
  total: number;
  offset: number;
  size: number;
  onMove: (offset: number) => void;
}) {
  if (total <= size && offset === 0) return null;
  const end = Math.min(offset + size, total);
  return (
    <nav className="pager" aria-label="Pages">
      <span>
        {end > offset ? `${offset + 1}–${end} of ${total}` : `Nothing here, ${total} in total`}
      </span>
      <button
        type="button"
        disabled={offset === 0}
        onClick={() => {
          onMove(Math.max(0, offset - size));
        }}
      >
        Previous
      </button>
      <button
        type="button"
        disabled={end >= total}
        onClick={() => {
          onMove(offset + size);
        }}
      >
        Next
      </button>
    </nav>
  );
}

/** A wide table scrolls inside its own box, which the keyboard can reach. */
export function TableScroll({ label, children }: { label: string; children: ReactNode }) {
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="table-scroll" role="region" aria-label={label} tabIndex={0}>
      {children}
    </div>
  );
}

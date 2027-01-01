import { Component, useEffect, useRef } from "react";
import type { ReactNode } from "react";
import { Navigate, NavLink, Outlet, Route, Routes, useLocation } from "react-router";

import { useProposals, useSystem } from "./api/queries";
import { PageHeader } from "./components/ui";
import { ApprovalPage } from "./features/approvals/ApprovalPage";
import { ApprovalsPage } from "./features/approvals/ApprovalsPage";
import { EvaluationsPage } from "./features/evaluations/EvaluationsPage";
import { NotFoundPage } from "./features/NotFoundPage";
import { OperationsPage } from "./features/operations/OperationsPage";
import { IdentityProvider, StaffPicker } from "./features/staff/identity";
import { TicketPage } from "./features/tickets/TicketPage";
import { TicketsPage } from "./features/tickets/TicketsPage";
import { moment } from "./lib/format";

/** A bug in one screen must not leave a blank page, or half a record, on display. */
class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert">
        <PageHeader title="This page could not be shown" />
        <p>
          Anything you just submitted may have been recorded. Reload the page to check before you
          repeat it.
        </p>
      </div>
    );
  }
}

/** What this server runs with, so that nobody mistakes the demo for the real thing. */
function Environment() {
  const { data } = useSystem();
  if (!data) return null;
  return (
    <div className="environment">
      <h2>This server</h2>
      <p>
        {data.agent_model_id === null
          ? "Agent switched off: no model configured."
          : data.offline_stand_in
            ? "Agent uses fixed rules in place of a language model."
            : `Agent model: ${data.agent_model_id}.`}
      </p>
      {!data.classifier_loaded && <p>No intent classifier loaded.</p>}
      {data.policy_clock_fixed && (
        <p>
          Policy clock is fixed at {moment(data.policy_now)} to match the demo data. Runs and
          decisions carry the real time.
        </p>
      )}
    </div>
  );
}

function Layout() {
  const pending = useProposals({ status: "pending_approval", limit: 1, offset: 0 });
  const waiting = pending.data?.total ?? 0;
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  const shown = useRef(pathname);
  useEffect(() => {
    // A new screen: keyboard and screen reader start at its top, not where the old link was.
    if (shown.current === pathname) return;
    shown.current = pathname;
    main.current?.focus();
    window.scrollTo(0, 0);
  }, [pathname]);
  return (
    <div className="shell">
      <a className="skip" href="#content">
        Skip to content
      </a>
      <div className="side">
        <p className="brand">
          RelayOps<span>Support operations</span>
        </p>
        <nav aria-label="Main">
          <NavLink to="/tickets">Tickets</NavLink>
          <NavLink to="/approvals">
            Approvals
            {waiting > 0 && (
              <span className="count">
                {waiting}
                <span className="visually-hidden"> waiting</span>
              </span>
            )}
          </NavLink>
          <NavLink to="/operations">Operations</NavLink>
          <NavLink to="/evaluations">Evaluations</NavLink>
        </nav>
        <div className="identity">
          <StaffPicker id="acting-as" label="Acting as" />
          <p>Demo shortcut: there is no login.</p>
        </div>
        <Environment />
      </div>
      <main id="content" tabIndex={-1} ref={main}>
        <ErrorBoundary key={pathname}>
          <Outlet />
        </ErrorBoundary>
      </main>
    </div>
  );
}

export function App() {
  return (
    <IdentityProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Navigate to="/tickets" replace />} />
          <Route path="tickets" element={<TicketsPage />} />
          <Route path="tickets/:id" element={<TicketPage />} />
          <Route path="approvals" element={<ApprovalsPage />} />
          <Route path="approvals/:id" element={<ApprovalPage />} />
          <Route path="operations" element={<OperationsPage />} />
          <Route path="evaluations" element={<EvaluationsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </IdentityProvider>
  );
}

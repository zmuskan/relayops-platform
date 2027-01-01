# Phase 7 plan: the operations console

Sources: design §2, §11, §15; `docs/api/contracts.md`; `docs/architecture/agent-state.md`; audit section 7. Backlog: P7-01 to P7-03, A-08. Base: `master` at aa8dfc4.

**In scope:** the read endpoints the screens need, ticket assignment, and `apps/web` in React and TypeScript with five screens: ticket inbox, investigation workspace, approval centre, operations, evaluation centre.
**Out of scope:** authentication, serving the built site from FastAPI and Docker (9), `evaluation_runs` and agent scenarios (8), customer messages through the API (P6-R07), any change to the approval gate, the agent or its rules.

## What is missing today (A-08)

| Screen needs | Today | Plan |
|---|---|---|
| Staff to choose from | nothing | `GET /staff` |
| Customer, accounts, cards, transactions of a ticket | nothing | `GET /tickets/{id}/customer` |
| Intent, confidence, uncertainty | stored on `tickets`, not returned | fields on `TicketSummary` |
| Priority | no column, no definition | derived from recorded facts, see B |
| Assignment | no column | migration 0009 and `PUT /tickets/{id}/assignment` |
| Search, filters, total | status filter only | query parameters and `total` on `GET /tickets` |
| Proposal target, customer, decision, result | ids only | `GET /proposals/{id}`; customer and ticket code in the list |
| Policy text behind a citation | source, version, section | `GET /policies/{source_id}/versions/{version}` |
| Run history | only through one ticket | `GET /runs` |
| Totals, tool metrics | nothing | `GET /operations/summary` |
| Evaluation results | contract only | `GET /evaluations` over the saved reports, see D |
| Which clock and model the server uses | nothing | `GET /system` |

## Decisions

### A. Assignment
`tickets.assigned_staff_id` (nullable, FK `staff`), and `UPDATE (assigned_staff_id)` for `relay_app`, which already updates this table column by column. Body: `{staff_id: int | null, changed_by: int}`. One transaction locks the ticket, updates it and writes the audit event `ticket.assigned` (actor `console`, with the previous and new value). Assignment is information for people: no rule, tool or gate reads it. The agent's tools do not return it.

### B. Priority is derived, not stored
Nobody has given a policy for it, so the console shows what the records already say and names the reason:

| Level | When (ticket not resolved) |
|---|---|
| `high` | an escalation for `suspected_fraud` or `high_amount` |
| `medium` | any other escalation, or status `escalated` or `awaiting_approval` |
| `normal` | everything else, and every resolved ticket |

It is one SQL expression, used for display, filter and order. SLA dates are shown next to it and do not feed it: they are set when a run starts, so most seeded tickets have none.

### C. Classification state
From stored columns, as Phase 6 writes them: no confidence = `unclassified`; confidence without intent = `uncertain`; both = `classified`. The list never shows an uncertain guess as an intent. The workspace shows it from the run's `classify` step, marked as ignored.

### D. Evaluation centre reads saved reports
Phase 8 adds `evaluation_runs`. Until then the results that exist are the committed JSON files of Phases 3, 4 and 6. `GET /evaluations` reads a fixed list of those files and returns one shape: kind, title, provenance (`historical` or `reproduced`), date (null if the file holds none), commit, report path and a table of configurations with their metrics. It calculates nothing. Loading them into a new table now would mean inventing start and end times that two of the files do not record. A missing or malformed file is an error that names the report, never a silent gap. Kinds without a saved run return an empty list and the screen says so.

### E. Operations numbers
All from `agent_runs`, `tool_invocations`, `audit_events`, `action_proposals`, `approvals`, `escalations`, in SQL, with an optional `since`.
- **Working time** of a run is the sum of its steps' recorded `duration_ms`. Started-to-finished also counts the hours a person took to decide, so it is shown separately, as is the time spent waiting for a decision.
- Percentiles come with their sample count, and are null without samples.
- Cost is reported as known only if no run in the window is marked unpriced.
- Runs made with the offline stand-in carry its model id, and the screen says what that is.

### F. The timeline becomes typed
`GET /runs/{id}` keeps its JSON, but `TimelineEvent` becomes a union on `kind`, so the generated TypeScript types know what a tool call holds. Node details stay a dictionary: each step records different facts.

### G. Safety
- The browser talks to the API only. Approve and reject call `POST /proposals/{id}/decision`. No other button changes money or cards, and there is no execute endpoint to call.
- The server decides everything again: the supervisor limit, expiry and state shown in the UI are hints. A refusal is shown with its reason and the proposal reloads.
- Double submission: the buttons lock while a request is open, a decision is never retried automatically, and after an unclear failure (network, 5xx) the screen reloads the proposal before it offers a decision again. The database records one decision per proposal in any case.
- Customer text, policy text and tool output are rendered as text. No HTML or Markdown rendering. CSP is left to Phase 9, which serves the site.
- Account numbers are masked by the API. Phone and email are not returned: no screen needs them.
- No CORS is added. In development Vite forwards `/api` to the API, so the browser sees one origin.
- The staff picker says it is a demo shortcut, in the page header and in the decision form. Nobody is preselected.

### H. Frontend stack
React 19, TypeScript 5.9 (the newest that the type generator and the linter support), Vite, React Router, TanStack Query, and plain CSS with design tokens. No component library, no chart library: the screens are tables, timelines and a few bars. Types are generated from the API's OpenAPI document (`openapi-typescript`), and a check fails if they are out of date, so the UI cannot drift from the API. `openapi-fetch` gives a typed client. Errors go through one place that turns a status and a code into a message.

Tests: Vitest, Testing Library and MSW for components and screens (loading, empty, error, double submission); Playwright with axe against the real API, MCP server and database.

```
apps/web/src/
  api/          generated types, client, errors, queries
  components/   table, badge, state messages, pager, page header
  features/     tickets/ approvals/ operations/ evaluations/ staff/
  lib/          money, time, labels
  routes.tsx
```

Look: a dense, light, neutral console with one dark teal accent; status colours always come with words; tabular figures; IST times with the date.

### I. Polling
`GET /runs/{id}` every 1.5 s while `running`, every 10 s while `awaiting_approval`, otherwise never. The approval queue refreshes every 15 s: `GET /proposals` also expires overdue proposals, which is its documented behaviour. Polling stops in a hidden tab.

## Backend layout
`db/console.py` (queries), `api/console.py` (staff, system, tickets, customer, assignment, policies), `api/operations.py` (runs, summary), `api/evaluations.py`. `GET /tickets` and `GET /tickets/{id}` move out of `api/cases.py`; starting, resuming and deciding stay there.

## Order and proof
1. Migration 0009, grants test, schema test. 2. Endpoints, tests first. 3. Contract and types. 4. Screens with component tests. 5. Browser tests over the real stack: investigate, approve, reject, high-value refusal, history, evidence, API down, empty. 6. CI jobs for lint, types, unit, build, type drift, and the browser suite. 7. Architect and both QA agents. 8. Saved run and screenshots under `reports/phase7/`.

## Changes after the architect's review (these win over the text above)

1. **Failed resume.** The approval centre shows three states: decision recorded, execution pending or failed (with the run's `failure_reason`), executed. "Retry" calls `POST /runs/{id}/resume` and appears only if the proposal is decided and the run is not finished. Only an approval authorises an action; a retry continues what was authorised, and the database checks it again.
2. **What the approver sees before deciding:** the customer's messages, the target record, the decision rule, the policy sections with their text, every escalation reason, uncertainty, KYC, expiry and the supervisor hint. Loss detection is a word list, so the form asks the approver to read the ticket.
3. **Priority** gains `unassessed`: no finished or waiting run and no escalation. It sorts between `medium` and `normal`. Resolved tickets have no priority. The reason is returned with the level. Escalations of earlier runs count until the ticket is resolved.
4. **Browser tests in CI** use a test-only server: the real app, database, MCP server and graph, with stand-ins for the three models (language, intent, retrieval), because those are not in git. Each test has its own ticket.
5. **Operations window:** runs with `started_at >= since`, and the tools, steps, proposals and escalations of those runs; always joined to `agent_runs`. "Recorded step time" includes failed steps and never adds tool time. Decision wait is `decided_at - created_at` of decided proposals. Tokens and cost are broken down by model with priced and unpriced runs; the stand-in says "no language model used", not $0.
6. **Evaluations:** one shape that Phase 8 rows also fit (string key, nullable times), with `notes` holding the caveats from the report READMEs (uncommitted trees, latency not comparable). The contract is updated. Phase 6 holds a classifier report, so `agent` is empty.
7. **Assignment:** 404 for an unknown ticket or staff member, no event if nothing changes, `ticket_code` in the event (ids are reused after a rebuild). No assignment history by ticket id.
8. **Classification in the workspace** comes from the selected run; the ticket columns can still hold an earlier run's result.
9. **Policies** are grouped by section in chunk order, with effective date and superseded flag. Retrieval scores are labelled as rank scores.
10. **Tooling:** `tasks.py web-setup | web-dev | web-check | web-e2e`, Node pinned, lockfile committed, README steps including OneDrive.
11. **`/api`** is stripped by Vite. Phase 9 must mount the API there, because `/tickets` is also a screen.
12. **Cross-site requests:** a state-changing request whose `Origin` is not the host it was sent to is refused (403). A POST without a body needs no preflight, so without this any web page could start a run.
13. **Two clocks:** SLA dates use the policy clock from `GET /system`; proposal expiry uses real time.
14. `total` on every list; `%` and `_` escaped in search; refetch right after a decision; overdue proposals shown as overdue.

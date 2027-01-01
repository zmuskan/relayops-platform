# HANDOFF

Read this first. It tells any human or agent collaborator what is done, what is next and how to pick up.
Update it after every task (newest state at the top of **Current state**).

- Repo: https://github.com/zmuskan/relayops-platform (public). Never push to the original `musu-bot-15/relayops-platform`.
- Latest audit: `docs/audits/2026-12-30-forensic-audit.md` (exact remaining work per phase)
- What we build: `docs/superpowers/specs/2026-11-22-relayops-design.md` (source of truth)
- How we work: `AGENTS.md` (rules for every contributor) and `CLAUDE.md` (lead-engineer notes)
- Work list: `docs/backlog.md`
- Starting a new agent? Paste the prompt in `docs/AGENT_START_PROMPT.md`.

## Current state (2027-01-01)

| Phase | Topic | Status | Branch / commit |
|---|---|---|---|
| 1 | Architecture, scaffolding, DB roles, append-only audit | Approved, merged | `master` |
| 2 | Data engineering and database | Approved, merged | `master` (3ca2221) |
| 3 | ML intent classifier | Approved, merged | `master` (3643ba1) |
| 4 | RAG over policy documents | Approved, merged. Generation + Ragas evaluation (P4-04) not built | `master` |
| 5 | MCP server + approval gate | Built, reviewed, merged | `master` (6cf702f) |
| 6 | Agent orchestration (LangGraph) | Built, reviewed, merged. No real language model run yet | `master`, pull request 3 |
| 7 | React + TypeScript frontend | Built, reviewed, merged | `master` (c9d8de7), pull request 4 |
| 8 | Evaluation and reliability | Built, **not merged**: pull request 5 is open. No real language model run yet | `claude/project-thread-u890ys`, pull request 5 |
| 9 | Deployment (Docker, OTel, CI) and docs | Not started | — |

`master` holds every merged phase (1 to 7). The `phase-4` branch is kept as history; everything on it is in `master`. The owner approved Phases 4–9 on 2026-12-30, so the phase gate needs no further approval for routine work. Ask only for unresolved architecture decisions, missing credentials, destructive operations or spending.

## Previous steps (what is done)

- **Phase 1:** `tasks.py`, Settings, logging, DB engine per role, Alembic, roles `relay_app` / `relay_readonly` / `relay_tools` / `relay_approver` / `relay_executor`, append-only `audit_events` (UPDATE/DELETE/TRUNCATE rejected), FastAPI `/health`, spec docs in `docs/architecture/`, `docs/api/`, `docs/security/`, ADRs in `docs/decisions/`, CI workflow.
- **Phase 2:** synthetic bank data, full schema (migrations up to 0004), `rebuild-db`, data download with pinned revisions and SHA-256.
- **Phase 3:** BANKING77 + CLINC150 OOD, TF-IDF/embedding baselines and MiniLM fine-tune, temperature scaling, threshold keeping 95% val coverage. Selected model: MiniLM fine-tune seed 1 (val F1 0.9355, test 0.9229), served at `/classify`. Reproduced on 2026-12-30 by retraining on CPU: test 0.9234. Reports in `reports/phase3/`, start with its README.
- **Phase 4:** 11 policy docs in `knowledge/source_documents/` (POL-DISPUTE v1 superseded by v2), section chunking (≤220 words, 56 chunks), migration 0005 (`knowledge_chunks.embedder`), hybrid retrieval (pgvector cosine + BM25 + RRF k=60 + cross-encoder rerank), refusal threshold, cited-answer generation with strict citation check (tested with `FakeLLM` only), 56-question eval set. Test split: hybrid+rerank Recall@5 0.938, MRR 0.910, nDCG@5 0.882; 0 superseded leaks. Report: `reports/phase4/retrieval_comparison.md`. **No OpenAI calls made.**
- **Phase 4 reconciliation (2026-12-30):** defects fixed after architect and QA review (audit section 4). The evaluation was reproduced with the real models: the method in use gives exactly the saved metrics. Historical and new reports sit side by side; `reports/phase4/README.md` explains the one difference (plain hybrid, a tie-order defect).
- **Phase 5 (2026-12-30):** migrations 0006–0007 (runs, tool calls, proposals, approvals, escalations and the database functions `record_decision`, `expire_proposals`, `execute_approved_action`), MCP server with 10 tools, 3 resources and 2 prompts, client gateway with the stage allow-list, injected customer and one row per call. Plan and decisions on A1–A8: `docs/superpowers/plans/2026-12-30-phase5-mcp.md`. Contract: `docs/architecture/mcp-tools.md`. Gate rules: `docs/security/permissions.md`. Saved runs: `reports/phase5/`. Reviewed by the architect and both QA agents. QA found one serious bug, now fixed: a second refund returned the first one's proposal.
- **Phase 6 (2027-01-01):** migration 0008 (checkpoint tables, three escalation reasons), the 13-stage graph, pure decision rules, resume and recovery, SLA due dates, tokens and cost per run, and the ticket, run, proposal and decision endpoints. Plan: `docs/superpowers/plans/2027-01-01-phase6-agent.md`. As built: `docs/architecture/agent-state.md`. Decision: `docs/decisions/0010-sync-checkpointer-and-uncertain-tickets.md`. Example ticket with the real classifier: `reports/phase6/README.md`. The classifier gets that ticket wrong (`transaction_charged_twice`, confidence 0.349) but marks it uncertain, so the guess is ignored and the bank record decides. Reviews found no approval bypass and no double execution. They did find theft reports that could still lead to an unblock proposal, and unsafe model wording that passed the filter; both are fixed, and the model now writes nothing about money or cards. **No OpenAI calls made.**
- **Phase 7 (2027-01-01):** the support console in `apps/web` (tickets, workspace, approvals, operations, evaluations) and the endpoints it needed (A-08): system, staff, customer, assignment, search, policies, proposal detail, runs, totals, saved evaluations. Migration 0009: `tickets.assigned_staff_id`, one column grant, and a trigger so that only the API writes `ticket.*` audit events. The approval gate, the agent and its rules are unchanged. Plan: `docs/superpowers/plans/2027-01-01-phase7-frontend.md`. Decision: `docs/decisions/0011-console-types-and-browser-tests.md`. Walk-through with the real classifier and pictures: `reports/phase7/README.md`. Reviewed by the architect and both QA agents: no way around the gate was found. Fixed after review: an approval clicked while offline would have been sent later; the start button claimed that a run only reads; approvers did not see a second waiting ticket; any page could reach the API by DNS rebinding; `rebuild-db` failed after an escalated dispute. **No OpenAI calls made.**
- **Phase 8 (2027-01-01):** `relayops/evaluation` with three commands (`eval-agent`, `eval-intent`, `eval-stateset`), 34 scenarios, 13 attacks, failure tests with real components, classifier error analysis. Start with `reports/phase8/README.md`. No migration; `evaluation_runs` was dropped (decision 0012). Plan: `docs/superpowers/plans/2027-01-01-phase8-evaluation.md`. Three changes to the product: better loss and theft word lists (they still miss 16 of 50 unseen wordings), no unblock for a ticket that mentions no card, PIN or ATM, and the approval page asks for a new confirmation after any refused decision or changed record. The gate, the tools and the policy on card unblocks are unchanged. **No OpenAI calls made.**
- Last full check (Phase 8): 1,531 passed, 4 deselected (3 model tests and 1 slow training test; run separately, they passed), on local Postgres 18; 81 component tests and 17 browser tests passed; ruff, mypy, ESLint and TypeScript clean.
- Phase 7 check: 1,380 passed, 4 deselected (3 model tests and 1 slow training test), on local Postgres 18; 79 component tests and 17 browser tests passed; ruff, mypy, ESLint and TypeScript clean.
- Phase 6 check: 1,281 passed, 4 deselected (3 model tests and 1 slow training test; the 3 model tests were run separately on the newly trained classifier and passed), on local Postgres 18; ruff and mypy clean.
- Phase 5 check: 940 passed, 4 deselected (3 model tests and 1 slow training test; not re-run in this phase), on local Postgres 18; ruff and mypy clean.
- Phase 4 check: 567 passed, 4 deselected, on local Postgres 18.7; ruff and mypy clean. The 4 deselected tests (3 model, 1 slow) were run separately on the retrained model and passed. Before the fixes: 515 passed, reproducing the original handoff.

## Next steps (in order)

1. **Phase 9, deployment and release**, only when the owner says so. See "Phase 9 handoff" below.
2. Owner decisions that block nothing: P5-R01 (see below), P6-R01 to P6-R03, P7-R01, P7-R02, P8-R01, P8-R03, P8-R06, and whether to pay for a first run with a real model (P6-R04; estimate in `reports/phase8/README.md`).

**Unresolved policy decision (P5-R01):** should a rejected or expired card-unblock proposal permanently prevent a later one for that card? Today it does, for both, as the policy says literally. The owner asked on 2027-01-01 to keep this unchanged. Rejection is an explicit human decision; expiry only means nobody decided in time, so they may deserve different answers. Do not change it, add retries or resubmit without the owner's explicit approval and tests.

3. P4-04: build the generation and Ragas evaluation. Running it needs the owner's spend approval.

## Phase 9 handoff

Build, in this order, on a new branch from `master`. Acceptance criteria: P9-01 to P9-03 in `docs/backlog.md`, and the audit's "Remaining work by phase".

1. **Docker Compose:** Postgres 18 with pgvector (`pgvector/pgvector:pg18`, as in CI), the API, the built console. One address for both, with the API at `/api` (P7-R03). Roles first, then migrations, then data: the order is in step 4 below. The API refuses a second process on the same database, so run exactly one.
2. **Models in containers:** they are not in git. The API needs the trained classifier, MiniLM and the reranker in `~/.relayops`; decide between a mounted volume and a download step. Training takes 60 to 100 minutes on 4 CPU cores. The tool server never downloads (`HF_HUB_OFFLINE=1`).
3. **OpenTelemetry:** traces for runs, stages and tool calls. The durations already exist in `audit_events` and `tool_invocations`; never put ticket text, arguments or results on a span.
4. **CI:** format, lint, types, unit, integration and browser tests already run on every push. Missing: a build of the images, a secret scan, a dependency audit, and a check that migrations go down and up again on their own.
5. **Documents:** README screenshots, final ERD and contracts, demo instructions, release report.

Risks to settle there: P6-R06 (the one-process lock sits on one connection), P7-R06 (work done by polling), `Origin` checks behind HTTPS (P7-R03), and that there is no login. Nothing may be exposed publicly before that, or without the owner's approval.

## How to pick up (new machine / new agent)

1. `git clone https://github.com/zmuskan/relayops-platform.git` (`master` is the latest finished phase).
2. Install Python 3.12 and `uv`. Run `python tasks.py setup` (venv goes to `~/.relayops/venv`, outside the repo).
3. Copy `.env.example` to `.env` and fill it with **your own** Neon direct (non-`-pooler`) URLs for `relayops` and `relayops_test`, plus role passwords. Never commit `.env` or paste its contents anywhere.
4. `python tasks.py db-roles --target dev` and `--target test`, then `python tasks.py migrate --target dev` and `python tasks.py rebuild-db --target dev --yes` (rebuild needs a migrated database). No Neon? `.github/workflows/ci.yml` shows the same setup on the `pgvector/pgvector:pg18` image.
5. Models and datasets are **not** in git (they live in `~/.relayops/`): run `python tasks.py data-download`, `python tasks.py train-intent`, and `python tasks.py ingest-policies --target dev --embedder minilm`.
6. `python tasks.py check` must exit 0 before any commit.

Commands: `setup | check | test [--unit|--integration|--model] | lint | format | typecheck | migrate | db-roles | db-check | rebuild-db --target dev|test [--yes] | ingest-policies | eval-rag [--report-dir DIR] | eval-agent [--runs N] [--report-dir DIR] | eval-intent [--report-dir DIR] | eval-stateset [--report-dir DIR] | train-intent [--quick] [--allow-cpu] [--report-dir DIR] | data-download | gpu-check | demo | demo-approval | demo-agent [--report FILE] | rag-models | mcp-server | api | web-setup [--browser] | web-dev | web-check | web-e2e | web-types`.

The console needs Node.js 22 (`apps/web/.nvmrc`). `python tasks.py web-check` must also pass before a commit that touches `apps/web` or an API model.

## Rules that bite

- Phase gate: plan → architect review → owner approval → build → QA + architect → demo → commit. Owner approval for Phases 4–9 was given on 2026-12-30.
- Never call the real OpenAI API from tests, and never without the owner's spend approval.
- Every number in docs must come from a saved run under `reports/`.
- Integration tests hold advisory lock `test_database_lock` at session level; never take it again inside a test (deadlock).
- Commit only when `python tasks.py check` exits 0. Conventional Commits.

## Key decisions

Neon Postgres (Docker only in Phase 9) · OpenAI behind `LLMClient` · agent approach B (fixed stages; model picks read-only tools only in the investigate stage, max 6 calls) · React + TS in Phase 7 · `tasks.py` instead of make · Python 3.12 + uv · SQLAlchemy Core + psycopg 3 · money in integer paise · UTC storage · heavy folders in `~/.relayops/` · embedder MiniLM, refusal threshold -5.1555 (`knowledge/evaluation/rag_config.json`).

## Open issues

See `docs/backlog.md` for the full list. Most relevant now: P8-R01 to P8-R04; P6-R04 no real language model run; P4-R01 latency against Neon not re-measured since the round-trip fix; P4-R04 generation + Ragas evaluation not built; P4-R05 occasional Neon connection drops (rerun passes).

## Facts learned

- Neon owner role is `neondb_owner`; Postgres 18.7, pgvector 0.8.7 → CI image `pgvector/pgvector:pg18`.
- To make `relay_executor` own a function, the owner first needs `GRANT relay_executor TO current_user` (PG16+ SET ROLE rule).
- Use direct Neon hosts, not `-pooler`.
- MLflow prints an agent hint on import; silenced via `MLFLOW_DISABLE_AGENT_HINT=1`.
- Full check takes ~8 min on Neon, under 10 s on local Postgres (model tests excluded by default).
- Downloads need `huggingface.co`, `us.aws.cdn.hf.co`, `download.pytorch.org` and `download-r2.pytorch.org`. In a sandbox limited to those, set `HF_HUB_DISABLE_XET=1`.
- MCP SDK 2.4: tool failures arrive as results with `is_error`, not as exceptions; errors raised inside `async with Client` arrive in exception groups.
- The MCP server runs offline (`HF_HUB_OFFLINE=1`). Run `rag-models` once per machine.
- Migrations 0006–0007 were edited before merge. A database migrated from an earlier commit of this branch must be recreated.
- To re-run an evaluation without touching the saved results: `eval-rag --report-dir <folder>`, `train-intent --report-dir <folder>`.
- LangGraph 1.3.6: on resume the interrupted node runs again from its start; `Command(resume=...)` on a thread without a checkpoint silently starts a new run, so the code checks first. Use `durability="sync"`.
- psycopg's async mode does not work with the Windows event loop that can start child processes, so the sync checkpointer runs in worker threads.
- The fixture data ends on 20 November 2026. Set `RELAYOPS_DEMO_NOW` (in `.env.example`) or every waiting period counts as over.
- The browser tests run the real stack on the test database, with the language model, classifier and policy search scripted (`tests/end_to_end/server.py`). They and the integration tests share one lock, so they wait for each other.
- After any change to an API model run `web-types`; `test_api_schema.py` fails otherwise.
- TanStack Query pauses writes while the browser is offline and sends them later. `networkMode: "always"` turns that off; keep it.
- Going back past migration 0008 refuses while newer escalation reasons exist. `rebuild-db` clears escalations first.
- Migration 0009 was edited before merge. A database migrated from an earlier commit of this branch must be recreated.
- Only one API process per database: a second one refuses to start.
- `eval-agent` rebuilds the test database and holds its lock. Run it alone: anything else that uses the processor distorts its times.
- The repository's reports name a commit. Run an evaluation from a clean tree, or the name ends in `-dirty`.
- Codex (if used) cannot run `uv` or pytest `tmp_path` in its sandbox; rerun those yourself.

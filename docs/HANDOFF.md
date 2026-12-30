# HANDOFF

Read this first. It tells any human or agent collaborator what is done, what is next and how to pick up.
Update it after every task (newest state at the top of **Current state**).

- Repo: https://github.com/zmuskan/relayops-platform (public). Never push to the original `musu-bot-15/relayops-platform`.
- Latest audit: `docs/audits/2026-12-30-forensic-audit.md` (exact remaining work per phase)
- What we build: `docs/superpowers/specs/2026-11-22-relayops-design.md` (source of truth)
- How we work: `AGENTS.md` (rules for every contributor) and `CLAUDE.md` (lead-engineer notes)
- Work list: `docs/backlog.md`
- Starting a new agent? Paste the prompt in `docs/AGENT_START_PROMPT.md`.

## Current state (2026-12-30)

| Phase | Topic | Status | Branch / commit |
|---|---|---|---|
| 1 | Architecture, scaffolding, DB roles, append-only audit | Approved, merged | `master` |
| 2 | Data engineering and database | Approved, merged | `master` (3ca2221) |
| 3 | ML intent classifier | Approved, merged | `master` (3643ba1) |
| 4 | RAG over policy documents | Approved, merged. Generation + Ragas evaluation (P4-04) not built | `master` |
| 5 | MCP server + approval gate | Built, tested and reviewed | `claude/project-thread-wwwvje`, merged by pull request |
| 6 | Agent orchestration (LangGraph) | Not started | — |
| 7 | React + TypeScript frontend | Not started | — |
| 8 | Evaluation and reliability | Not started | — |
| 9 | Deployment (Docker, OTel, CI) and docs | Not started | — |

`master` holds every merged phase. The `phase-4` branch is kept as history; everything on it is in `master`. The owner approved Phases 4–9 on 2026-12-30, so the phase gate needs no further approval for routine work. Ask only for unresolved architecture decisions, missing credentials, destructive operations or spending.

## Previous steps (what is done)

- **Phase 1:** `tasks.py`, Settings, logging, DB engine per role, Alembic, roles `relay_app` / `relay_readonly` / `relay_tools` / `relay_approver` / `relay_executor`, append-only `audit_events` (UPDATE/DELETE/TRUNCATE rejected), FastAPI `/health`, spec docs in `docs/architecture/`, `docs/api/`, `docs/security/`, ADRs in `docs/decisions/`, CI workflow.
- **Phase 2:** synthetic bank data, full schema (migrations up to 0004), `rebuild-db`, data download with pinned revisions and SHA-256.
- **Phase 3:** BANKING77 + CLINC150 OOD, TF-IDF/embedding baselines and MiniLM fine-tune, temperature scaling, threshold keeping 95% val coverage. Selected model: MiniLM fine-tune seed 1 (val F1 0.9355, test 0.9229), served at `/classify`. Reproduced on 2026-12-30 by retraining on CPU: test 0.9234. Reports in `reports/phase3/`, start with its README.
- **Phase 4:** 11 policy docs in `knowledge/source_documents/` (POL-DISPUTE v1 superseded by v2), section chunking (≤220 words, 56 chunks), migration 0005 (`knowledge_chunks.embedder`), hybrid retrieval (pgvector cosine + BM25 + RRF k=60 + cross-encoder rerank), refusal threshold, cited-answer generation with strict citation check (tested with `FakeLLM` only), 56-question eval set. Test split: hybrid+rerank Recall@5 0.938, MRR 0.910, nDCG@5 0.882; 0 superseded leaks. Report: `reports/phase4/retrieval_comparison.md`. **No OpenAI calls made.**
- **Phase 4 reconciliation (2026-12-30):** defects fixed after architect and QA review (audit section 4). The evaluation was reproduced with the real models: the method in use gives exactly the saved metrics. Historical and new reports sit side by side; `reports/phase4/README.md` explains the one difference (plain hybrid, a tie-order defect).
- **Phase 5 (2026-12-30):** migrations 0006–0007 (runs, tool calls, proposals, approvals, escalations and the database functions `record_decision`, `expire_proposals`, `execute_approved_action`), MCP server with 10 tools, 3 resources and 2 prompts, client gateway with the stage allow-list, injected customer and one row per call. Plan and decisions on A1–A8: `docs/superpowers/plans/2026-12-30-phase5-mcp.md`. Contract: `docs/architecture/mcp-tools.md`. Gate rules: `docs/security/permissions.md`. Saved runs: `reports/phase5/`. Reviewed by the architect and both QA agents. QA found one serious bug, now fixed: a second refund returned the first one's proposal.
- Last full check (Phase 5): 940 passed, 4 deselected (3 model tests and 1 slow training test; not re-run in this phase), on local Postgres 18; ruff and mypy clean.
- Phase 4 check: 567 passed, 4 deselected, on local Postgres 18.7; ruff and mypy clean. The 4 deselected tests (3 model, 1 slow) were run separately on the retrained model and passed. Before the fixes: 515 passed, reproducing the original handoff.

## Next steps (in order)

1. **Phase 6, agent orchestration**, on a new branch: settle A9–A12 in the plan (uncertain tickets, demo clock, `LLMClient` tool calling, checkpointer DDL). Read "What Phase 5 provides for this" in `docs/architecture/agent-state.md` first. Call tools only through `ToolGateway`.
2. Backlog P5-R01 is a policy question for the owner; it blocks nothing.
3. Phases 7–9 per the audit's "Remaining work by phase".
4. P4-04: build the generation and Ragas evaluation. Running it needs the owner's spend approval.

## How to pick up (new machine / new agent)

1. `git clone https://github.com/zmuskan/relayops-platform.git` (`master` is the latest finished phase).
2. Install Python 3.12 and `uv`. Run `python tasks.py setup` (venv goes to `~/.relayops/venv`, outside the repo).
3. Copy `.env.example` to `.env` and fill it with **your own** Neon direct (non-`-pooler`) URLs for `relayops` and `relayops_test`, plus role passwords. Never commit `.env` or paste its contents anywhere.
4. `python tasks.py db-roles --target dev` and `--target test`, then `python tasks.py migrate --target dev` and `python tasks.py rebuild-db --target dev --yes` (rebuild needs a migrated database). No Neon? `.github/workflows/ci.yml` shows the same setup on the `pgvector/pgvector:pg18` image.
5. Models and datasets are **not** in git (they live in `~/.relayops/`): run `python tasks.py data-download`, `python tasks.py train-intent`, and `python tasks.py ingest-policies --target dev --embedder minilm`.
6. `python tasks.py check` must exit 0 before any commit.

Commands: `setup | check | test [--unit|--integration|--model] | lint | format | typecheck | migrate | db-roles | db-check | rebuild-db --target dev|test [--yes] | ingest-policies | eval-rag [--report-dir DIR] | train-intent [--quick] [--allow-cpu] [--report-dir DIR] | data-download | gpu-check | demo | demo-approval | rag-models | mcp-server | api`.

## Rules that bite

- Phase gate: plan → architect review → owner approval → build → QA + architect → demo → commit. Owner approval for Phases 4–9 was given on 2026-12-30.
- Never call the real OpenAI API from tests, and never without the owner's spend approval.
- Every number in docs must come from a saved run under `reports/`.
- Integration tests hold advisory lock `test_database_lock` at session level; never take it again inside a test (deadlock).
- Commit only when `python tasks.py check` exits 0. Conventional Commits.

## Key decisions

Neon Postgres (Docker only in Phase 9) · OpenAI behind `LLMClient` · agent approach B (fixed stages; model picks read-only tools only in the investigate stage, max 6 calls) · React + TS in Phase 7 · `tasks.py` instead of make · Python 3.12 + uv · SQLAlchemy Core + psycopg 3 · money in integer paise · UTC storage · heavy folders in `~/.relayops/` · embedder MiniLM, refusal threshold -5.1555 (`knowledge/evaluation/rag_config.json`).

## Open issues

See `docs/backlog.md` for the full list. Most relevant now: audit findings A9–A13; P4-R01 latency against Neon not re-measured since the round-trip fix; P4-R03 thin refusal evidence (5 unanswerable per split); P4-R04 generation + Ragas evaluation not built; P4-R05 occasional Neon connection drops (rerun passes); P3-R02 flagship ticket is `uncertain`, and its top intent changed on retraining; P1-C06 LangGraph checkpointer DDL.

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
- Codex (if used) cannot run `uv` or pytest `tmp_path` in its sandbox; rerun those yourself.

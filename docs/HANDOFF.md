# HANDOFF

Read this first. It tells any human or agent collaborator what is done, what is next and how to pick up.
Update it after every task (newest state at the top of **Current state**).

- Repo: https://github.com/musu-bot-15/relayops-platform (private)
- What we build: `docs/superpowers/specs/2026-11-22-relayops-design.md` (source of truth)
- How we work: `AGENTS.md` (rules for every contributor) and `CLAUDE.md` (lead-engineer notes)
- Work list: `docs/backlog.md`
- Starting a new agent? Paste the prompt in `docs/AGENT_START_PROMPT.md`.

## Current state (2026-11-30)

| Phase | Topic | Status | Branch / commit |
|---|---|---|---|
| 1 | Architecture, scaffolding, DB roles, append-only audit | Approved, merged | `master` |
| 2 | Data engineering and database | Approved, merged | `master` (3ca2221) |
| 3 | ML intent classifier | Approved, merged | `master` (3643ba1) |
| 4 | RAG over policy documents | **Done, awaiting owner approval** | `phase-4` (fa708c8) |
| 5 | MCP server + approval gate | Not started | — |
| 6 | Agent orchestration (LangGraph) | Not started | — |
| 7 | React + TypeScript frontend | Not started | — |
| 8 | Evaluation and reliability | Not started | — |
| 9 | Deployment (Docker, OTel, CI) and docs | Not started | — |

`master` = Phase 3. Phase 4 lives only on `phase-4` until the owner approves it.

## Previous steps (what is done)

- **Phase 1:** `tasks.py`, Settings, logging, DB engine per role, Alembic, roles `relay_app` / `relay_readonly` / `relay_tools` / `relay_approver` / `relay_executor`, append-only `audit_events` (UPDATE/DELETE/TRUNCATE rejected), FastAPI `/health`, spec docs in `docs/architecture/`, `docs/api/`, `docs/security/`, ADRs in `docs/decisions/`, CI workflow.
- **Phase 2:** synthetic bank data, full schema (migrations up to 0004), `rebuild-db`, data download with pinned revisions and SHA-256.
- **Phase 3:** BANKING77 + CLINC150 OOD, TF-IDF/embedding baselines and MiniLM fine-tune, temperature scaling, threshold keeping 95% val coverage. Selected model: MiniLM fine-tune seed 1 (val F1 0.9355, test 0.9229), served at `/classify`. Reports in `reports/phase3/`.
- **Phase 4:** 11 policy docs in `knowledge/source_documents/` (POL-DISPUTE v1 superseded by v2), section chunking (≤220 words, 56 chunks), migration 0005 (`knowledge_chunks.embedder`), hybrid retrieval (pgvector cosine + BM25 + RRF k=60 + cross-encoder rerank), refusal threshold, cited-answer generation with strict citation check (tested with `FakeLLM` only), 56-question eval set. Test split: hybrid+rerank Recall@5 0.938, MRR 0.910, nDCG@5 0.882; 0 superseded leaks. Report: `reports/phase4/retrieval_comparison.md`. **No OpenAI calls made.**
- Last full check on `phase-4`: 515 passed, 4 deselected; ruff and mypy clean.

## Next steps (in order)

1. **Owner approves Phase 4** → merge `phase-4` into `master`, push.
2. **Optional, owner spend approval required (~$1 cap):** `python tasks.py eval-rag --with-llm` for real generation + Ragas numbers (backlog P4-R04).
3. **Phase 5 — MCP server + approval gate:** write the plan in `docs/superpowers/plans/` (superpowers `writing-plans`), architect review, owner approval, then build on a new branch `phase-5`. Scope: backlog P5-01..P5-03 and design doc. `execute_approved_action`, approval creation and the per-stage tool allow-list are **safety-critical: lead engineer only** (AGENTS.md §5).
4. Before Phase 6: profile retrieval latency (P4-R01) and decide how the agent handles uncertain-but-banking tickets (P3-R02).
5. Phases 6–9 per `docs/backlog.md`.

## How to pick up (new machine / new agent)

1. `git clone https://github.com/musu-bot-15/relayops-platform.git` then `git checkout phase-4` (latest work).
2. Install Python 3.12 and `uv`. Run `python tasks.py setup` (venv goes to `~/.relayops/venv`, outside the repo).
3. Copy `.env.example` to `.env` and fill it with **your own** Neon direct (non-`-pooler`) URLs for `relayops` and `relayops_test`, plus role passwords. Never commit `.env` or paste its contents anywhere.
4. `python tasks.py migrate --target dev` and `--target test`, then `python tasks.py db-roles --target dev|test` if roles are missing.
5. Models and datasets are **not** in git (they live in `~/.relayops/`): run `python tasks.py data-download`, `python tasks.py train-intent`, and `python tasks.py ingest-policies --target dev --embedder minilm`.
6. `python tasks.py check` must exit 0 before any commit.

Commands: `setup | check | test [--unit|--integration|--model] | lint | format | typecheck | migrate | db-roles | db-check | rebuild-db --target dev|test [--yes] | ingest-policies | eval-rag [--with-llm] | train-intent [--quick] | data-download | gpu-check | demo | api`.

## Rules that bite

- Phase gate: plan → architect review → owner approval → build → QA + architect → demo → commit → **stop for owner approval**. Do not start the next phase without it.
- Never call the real OpenAI API from tests, and never without the owner's spend approval.
- Every number in docs must come from a saved run under `reports/`.
- Integration tests hold advisory lock `test_database_lock` at session level; never take it again inside a test (deadlock).
- Commit only when `python tasks.py check` exits 0. Conventional Commits.

## Key decisions

Neon Postgres (Docker only in Phase 9) · OpenAI behind `LLMClient` · agent approach B (fixed stages; model picks read-only tools only in the investigate stage, max 6 calls) · React + TS in Phase 7 · `tasks.py` instead of make · Python 3.12 + uv · SQLAlchemy Core + psycopg 3 · money in integer paise · UTC storage · heavy folders in `~/.relayops/` · embedder MiniLM, refusal threshold -5.1555 (`knowledge/evaluation/rag_config.json`).

## Open issues

See `docs/backlog.md` for the full list. Most relevant now: P4-R01 retrieval latency 1.2–1.4 s/query; P4-R03 thin refusal evidence (5 unanswerable per split); P4-R04 real LLM + Ragas pending spend; P4-R05 occasional Neon connection drops (rerun passes); P3-R02 flagship ticket is `uncertain`; P1-C06 LangGraph checkpointer DDL.

## Facts learned

- Neon owner role is `neondb_owner`; Postgres 18.7, pgvector 0.8.7 → CI image `pgvector/pgvector:pg18`.
- To make `relay_executor` own a function, the owner first needs `GRANT relay_executor TO current_user` (PG16+ SET ROLE rule).
- Use direct Neon hosts, not `-pooler`.
- MLflow prints an agent hint on import; silenced via `MLFLOW_DISABLE_AGENT_HINT=1`.
- Full check takes ~8 min (Neon round-trips + model tests excluded by default).
- Codex (if used) cannot run `uv` or pytest `tmp_path` in its sandbox; rerun those yourself.

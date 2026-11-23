# HANDOFF

Read this first when resuming. Updated after every task.

## Current
- Phase 1 APPROVED, merged to master. Phase 2 plan APPROVED (docs/superpowers/plans/2026-11-22-phase2-data.md); executing on branch `phase-2`.
- Phase 2 APPROVED, merged to master (3ca2221).
- Phase 3 plan APPROVED (docs/superpowers/plans/2026-11-22-phase3-ml.md), branch `phase-3`. Ledger P3: Task 1 complete (torch 2.14.1+cu126 on Windows / 2.15.0+cpu on Linux via explicit uv indexes; MLSettings; train-intent, gpu-check, test --model; check excludes slow+model; ADR 0009). Next: Task 2 datasets (junior) + Codex handwritten OOD file.
- Phase 3 APPROVED, merged to master (3643ba1).
- Phase 4 (branch phase-4): Tasks 1-8 complete, awaiting owner approval. Results reports/phase4 (hybrid+rerank test nDCG@5 0.882, MiniLM chosen on dev, refusal threshold -5.1555, 0 superseded leaks). No OpenAI calls made (key exists in user env; spend not approved). Dev DB migrated to 0005 and re-ingested with MiniLM.
- Note: MLflow prints an 'agent hint' on import; silenced via MLFLOW_DISABLE_AGENT_HINT=1 (tasks.py + relayops.ml.configure_environment).
- Final state: 156 tests pass (incl. integration on Neon); ruff/mypy clean; demo + probe reports in `reports/phase1/`.
- Review gate done: functional QA all PASS; adversarial QA nothing broke; architect BLOCKING items fixed (empty .env values, test-DB guard) + should-fixes (column-limited audit INSERT via migration 0002, P0001 asserts, demo owner trigger steps, URL helpers in db/engine.py, tasks.py cwd anchoring + `api` command, CI --locked). Low items parked in docs/backlog.md (P1-R01..R05).
- Rulings: per-task review by lead; docs/ excluded from ruff; never commit unless `python tasks.py check` exit code is 0.

## Done
- 2026-11-22: Design doc `docs/superpowers/specs/2026-11-22-relayops-design.md`.
- 2026-11-22: Repo init; `AGENTS.md`, `CLAUDE.md`, `.claude/agents/` (junior-dev, senior-architect, qa-functional, qa-adversarial).

## Key decisions
Neon Postgres (Docker only in Phase 9) · OpenAI behind `LLMClient` · agent approach B (model picks read-only tools only in investigate stage, max 6) · React + TS in Phase 7 · 9 phases · `tasks.py` · Python 3.12 + uv · SQLAlchemy Core + psycopg 3 · project in OneDrive, heavy folders in `C:\Users\hardi\.relayops\` · Codex = intern, Claude = lead.

## Open issues
- User must create Neon project + `relayops` and `relayops_test` databases (Phase 1 task 2.5).
- OpenAI budget cap not yet stated (default: 3 eval repeats).

## Facts learned
- Neon owner role is `neondb_owner`. Postgres 18.7, pgvector 0.8.7 → CI image must be `pgvector/pgvector:pg18`.
- To make `relay_executor` own a function, owner first needs `GRANT relay_executor TO current_user` (PG16+ SET ROLE rule).
- User's first `.env` had `-pooler` hosts; lead switched to direct hosts (backup at `~/.relayops/.env.bak`).
- Integration suite takes ~80 s (Neon round-trips + per-session rebuild). Acceptable for now; revisit if it grows.

# HANDOFF

Read this first when resuming. Updated after every task.

## Current
- Phase 1 APPROVED, merged to master. Phase 2 plan APPROVED (docs/superpowers/plans/2026-11-22-phase2-data.md); executing on branch `phase-2`.
- Phase 2 APPROVED, merged to master (3ca2221).
- Phase 3 plan APPROVED (docs/superpowers/plans/2026-11-22-phase3-ml.md), branch `phase-3`. Ledger P3: Task 1 complete (torch 2.14.1+cu126 on Windows / 2.15.0+cpu on Linux via explicit uv indexes; MLSettings; train-intent, gpu-check, test --model; check excludes slow+model; ADR 0009). Next: Task 2 datasets (junior) + Codex handwritten OOD file.
- Ledger P3: ALL TASKS COMPLETE incl. review (run inline after subagent rate limits): functional + adversarial probes pass; leakage clean; fixes 2d7585f (pointer traversal, metadata validation, load-time label/width checks). check 420 passed (~7.5 min). Awaiting owner approval; next Phase 4 (RAG). Open: P3-R02 uncertain flagship routing (Phase 6).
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

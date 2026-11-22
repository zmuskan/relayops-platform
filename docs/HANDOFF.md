# HANDOFF

Read this first when resuming. Updated after every task.

## Current
- Phase 1 in progress on branch `phase-1`. Plan: `docs/superpowers/plans/2026-11-22-phase1-scaffolding.md`.
- Ledger: Tasks 1–5 complete. Task 5 (lead): roles.py bootstrap + migration 0001; 55 tests pass incl. 30 integration on Neon; dev DB migrated. Next: Task 6 (/health, junior-dev).
- Note: Codex sandbox blocks pytest tmp_path; lead re-runs tests outside the sandbox.
- Ruling: per-task review by lead (not a reviewer subagent per task) — CLAUDE.md + token budget — cost if wrong: defects found later at phase-end QA/architect review.
- Ruling: `docs/` excluded from ruff (ruff 0.15+ formats Markdown code blocks) — cost if wrong: none.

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

# HANDOFF

Read this first when resuming. Updated after every task.

## Current
- Phase 1 in progress on branch `phase-1`. Plan: `docs/superpowers/plans/2026-11-22-phase1-scaffolding.md`.
- Ledger: Task 1 complete. Next: Task 2 (`tasks.py`, Codex).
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

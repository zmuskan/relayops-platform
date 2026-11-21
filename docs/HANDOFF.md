# HANDOFF

Read this first when resuming. Updated after every task.

## Current
- Phase: 0/1 — architect review (Opus) applied to design; owner answered 3 questions (manual reversal after 2 business days, card unblock = approval + KYC, CLINC150 for OOD).
- Next step: user approves design → write Phase 1 plan (`superpowers:writing-plans`). Phase 1 migration must include roles `relay_app` and `relay_executor` (NOLOGIN) per design §6.

## Done
- 2026-11-22: Design doc `docs/superpowers/specs/2026-11-22-relayops-design.md`.
- 2026-11-22: Repo init; `AGENTS.md`, `CLAUDE.md`, `.claude/agents/` (junior-dev, senior-architect, qa-functional, qa-adversarial).

## Key decisions
Neon Postgres (Docker only in Phase 9) · OpenAI behind `LLMClient` · agent approach B (model picks read-only tools only in investigate stage, max 6) · React + TS in Phase 7 · 9 phases · `tasks.py` · Python 3.12 + uv · SQLAlchemy Core + psycopg 3 · project in OneDrive, heavy folders in `C:\Users\hardi\.relayops\` · Codex = intern, Claude = lead.

## Open issues
- User must create Neon project + `relayops` and `relayops_test` databases (Phase 1 task 2.5).
- OpenAI budget cap not yet stated (default: 3 eval repeats).

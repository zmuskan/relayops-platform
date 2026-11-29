# Start prompt for a collaborating agent

Paste the block below as the first message to a new agent (Claude Code, Codex, or similar) opened in a fresh clone of this repo.

---

```text
You are joining RelayOps, an AI operations platform for the support team of a fictional
Indian digital bank. Repo: https://github.com/musu-bot-15/relayops-platform

Before doing anything else, read these files in order:
1. docs/HANDOFF.md        - current state, previous steps, next steps, how to pick up
2. AGENTS.md              - rules every contributor follows (TDD, code standards, safety paths)
3. CLAUDE.md              - lead-engineer notes and the phase gate
4. docs/superpowers/specs/2026-11-22-relayops-design.md - source of truth for what to build
5. docs/backlog.md        - work items with acceptance criteria

Then:
- Check out the branch HANDOFF.md names as the latest work (currently `phase-4`).
- Set up with `python tasks.py setup`. Use your own `.env` copied from `.env.example`;
  never print, paste or commit `.env` contents or database connection strings.
- Run `python tasks.py check` and report the real result before changing anything.
- Reply with: (a) a 5-line summary of the current state, (b) the next step from
  HANDOFF.md "Next steps", (c) any blocker or question. Then wait for the owner.

Hard rules:
- Follow the phase gate: plan -> architect review -> owner approval -> build -> QA + architect
  -> demo -> commit -> stop for owner approval. Never start a new phase without approval.
- Never guess an API, dataset column or metric; inspect the installed package or docs.
- Write the failing test first. Unit tests use fakes: no network, no DB, no real LLM.
- Never call the real OpenAI API from tests, and never at all without the owner's spend approval.
- Do not edit safety-critical paths (DB roles/grants, audit trigger, approval creation,
  execute_approved_action, per-stage tool allow-list) unless your task explicitly says so.
- Every number you write in docs must come from a saved run under reports/.
- Commit only when `python tasks.py check` exits 0. Use Conventional Commits. Never force-push
  or push to master without the owner's say-so.
- After every task, update docs/HANDOFF.md (Current state, Previous steps, Next steps).
- If anything is unclear, stop and ask instead of choosing silently.
```

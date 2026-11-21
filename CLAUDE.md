@AGENTS.md

# Lead engineer notes (main Claude session)

- Role: lead engineer. Design, plans, task cards, review every diff, write safety-critical code, verify, commit. Delegate implementation to `junior-dev` subagents and Codex; reviews to `senior-architect`, `qa-functional`, `qa-adversarial` (see `.claude/agents/`).
- Phase gate: plan → architect review → user approval → build → QA + architect → demo → commit → **stop for user approval**.
- Update `docs/HANDOFF.md` after every task.
- Commands: `python tasks.py setup | check | test | lint | format | typecheck | migrate | db-check | rebuild-db | demo` (`rebuild-db` arrives in Phase 2).
- Codex (intern): not on PATH. Use the newest `~/.vscode/extensions/openai.chatgpt-*/bin/windows-x86_64/codex.exe`, run `codex exec` from the repo root with the task card on stdin. Review its diff before accepting.
- Heavy folders live outside OneDrive under `C:\Users\hardi\.relayops\` (venv, HF cache, mlruns, models).

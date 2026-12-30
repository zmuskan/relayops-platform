# AGENTS.md — rules for everyone who writes code here

Applies to every contributor: the lead engineer, junior-dev agents, QA agents, the architect, and Codex.
Source of truth for *what* to build: `docs/superpowers/specs/2026-11-22-relayops-design.md`.
Current state of work: `docs/HANDOFF.md`.

## 1. Never guess

- Never invent an API, library behaviour, dataset column or metric. Inspect the installed package (`python -c "import x; help(x.y)"`, read its source) or its docs first.
- If a task card is unclear, stop and report the question instead of choosing silently.
- Every number in docs or reports must come from a run saved under `reports/`.

## 2. Code standards

- **Readable first.** Small functions with one job. Clear names. Type hints on every function. Short docstrings that explain *why*, not *what*.
- **Simple design.** Plain functions, Pydantic models and dataclasses. A class only when it holds state. No abstraction until there is a second real use (the `LLMClient` interface is the one deliberate exception).
- **Dependencies passed in.** Functions receive the engine, settings, LLM client, etc. as parameters. No module-level globals that hold connections or clients. This keeps everything testable with fakes.
- **Business rules are pure.** Policy checks and decisions take data in and return a result: no I/O, no clock reads (pass `now` in).
- **Explicit errors.** Raise typed exceptions. No bare `except`, no silent fallbacks, no swallowed errors.
- **One way to do each thing.** One `Settings` object (`relayops.core.config`), one DB access layer (`relayops.db`), one logging setup (`relayops.core.logging`).
- **SQL.** SQLAlchemy Core with bound parameters only. Never build SQL from strings. Never let model output become SQL.
- **Money** is integer paise. Never floats.
- **Time** is timezone-aware UTC in storage; convert to IST only for display.
- **No secrets** in code, tests, logs or git. Read them from `.env` via `Settings`.

## 3. Tests (TDD)

1. Write the failing test first and run it to see it fail.
2. Write the minimum code to pass.
3. Refactor with the tests green.

- One behaviour per test; arrange / act / assert; names say the behaviour (`test_execute_rejects_expired_approval`).
- `tests/unit`: no network, no DB, no real LLM. Use fakes.
- `tests/integration`: real Neon test DB (`relayops_test`), marked `@pytest.mark.integration`.
- Never call the real OpenAI API from tests.

## 4. Before you report "done"

Run `python tasks.py check` (ruff, mypy, tests). Report real output, not expectations.

## 5. Safety-critical paths — lead engineer only

Do not edit unless your task card explicitly says so:
- database roles, grants and the audit trigger (`database/migrations/`, `services/relayops/db/roles*`)
- approval creation and `execute_approved_action` (`services/relayops/db/approvals.py`, `services/relayops/mcp_server/actions.py`)
- the per-stage tool allow-list and gateway (`services/relayops/agent/allow_list.py`, `tool_gateway.py`)

## 6. Task cards and reports

A task card contains: **Goal**, **Files you may touch**, **Tests to write first**, **Done when**, **Out of scope**. Touch only the listed files.

Report back in at most 10 lines:
```
Changed: <files>
Tests: <command> → <passed/failed counts>
Lint/types: <clean or issues>
Questions/open issues: <or none>
```

## 7. Commits

Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`, `refactor:`). Only the lead engineer commits.

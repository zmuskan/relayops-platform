# ADR 0006: Python task runner

## Status

Accepted, 2026-11-22

## Context

Project commands need to work from supported shells across the development environment. The design names `tasks.py` as the task runner, and the repository already exposes commands through it.

## Decision

Use `tasks.py` to expose setup, formatting, lint, type checking, tests, database operations and demo commands. It invokes tools through uv.

## Alternatives considered

- Make: not selected; the project uses a Python command entry point.
- Shell-specific scripts: would not provide the same cross-shell command interface.

## Consequences

Common project operations have one Python entry point. The runner must keep command arguments explicit so they work across shells.

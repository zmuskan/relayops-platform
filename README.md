# RelayOps

RelayOps is a portfolio and learning project for an AI operations platform used by the support team of a fictional Indian digital bank. It investigates support tickets using intent classification, policy retrieval and backend tools, with human approval required for state-changing actions. It is an operations workflow, not a chatbot.

**Status:** Phase 1 — scaffolding and database safety basics. No ML/RAG/agent results yet.

## Prerequisites

- Windows, macOS or Linux, with Python 3.12 managed by [uv](https://docs.astral.sh/uv/).
- A free Neon project with `relayops` and `relayops_test` databases.
- Direct (non-pooler) connection strings for both databases. Configure them in `.env` using the keys in `.env.example`.

## Quick start

```text
python tasks.py setup
# Edit .env and set the direct database connection strings and credentials.
python tasks.py db-roles --target dev
python tasks.py db-roles --target test
python tasks.py migrate --target dev
python tasks.py check
python tasks.py demo
```

The setup command creates `.env` from `.env.example` when needed and syncs the uv environment. The database role bootstrap and migrations use the selected target. The test database is configured separately for integration tests.

Integration tests need `RELAYOPS_TEST_OWNER_DATABASE_URL`; without it `check` skips them with a reason. That URL must point at a database whose name ends in `_test`: the test suite refuses anything else, because it rebuilds that database.

## Task commands

| Command | Purpose |
|---|---|
| `python tasks.py setup` | Create `.env` if absent and sync dependencies with uv. The first run downloads PyTorch with CUDA (about 2.5 GB on Windows) and can take a long while. |
| `python tasks.py format` | Format the project with Ruff. |
| `python tasks.py lint` | Run Ruff checks. |
| `python tasks.py typecheck` | Run mypy. |
| `python tasks.py test` | Run pytest. |
| `python tasks.py test --unit` | Run tests marked as non-integration. |
| `python tasks.py test --integration` | Run integration tests. |
| `python tasks.py check` | Run format check, lint, mypy and pytest. |
| `python tasks.py db-roles --target dev` | Bootstrap runtime roles and grants for development. Use `test` for the test target. |
| `python tasks.py migrate --target dev` | Upgrade the development database to the latest migration. Use `test` for the test target. |
| `python tasks.py db-check` | Run database checks. |
| `python tasks.py demo` | Run the Phase 1 demo. |
| `python tasks.py api` | Run the API with uvicorn. |

## Run the API

```text
python tasks.py api
```

Use `python tasks.py api`, not bare `uv run`, which would create a `.venv` inside the project.

## Project documentation

- [Design specification](docs/superpowers/specs/2026-11-22-relayops-design.md)
- [Architecture overview](docs/architecture/overview.md)
- [Database ERD](docs/architecture/erd.md)
- [MCP tools](docs/architecture/mcp-tools.md)
- [Agent state](docs/architecture/agent-state.md)
- [Permissions and security](docs/security/permissions.md)
- [Decision records](docs/decisions/)
- [Backlog](docs/backlog.md)

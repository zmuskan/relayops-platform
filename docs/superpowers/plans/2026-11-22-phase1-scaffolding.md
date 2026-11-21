# Phase 1 — Architecture & Scaffolding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A runnable, tested Python skeleton on Neon whose database safety basics (scoped roles, append-only audit) are proven, plus the technical spec documents later phases build from.

**Architecture:** One Python package `relayops` under `services/`, managed by uv. Settings from `.env`; one engine factory; Alembic migrations run as the Neon owner; runtime code connects as scoped roles. `tasks.py` (stdlib only) is the single entry point for setup, checks, migrations and the demo.

**Tech Stack:** Python 3.12, uv, FastAPI, Pydantic v2 + pydantic-settings, SQLAlchemy 2 Core, psycopg 3, Alembic, pytest, ruff, mypy, Neon Postgres + pgvector.

**Spec:** `docs/superpowers/specs/2026-11-22-relayops-design.md` (§3 constraints, §6 safety, §11 API, §13 layout, §14 testing, §18–19 team and standards). Contributor rules: `AGENTS.md`.

## Global Constraints

- Python **3.12**, pinned via uv (`.python-version`, `uv.lock`).
- Virtualenv at `C:\Users\hardi\.relayops\venv`: `UV_PROJECT_ENVIRONMENT` is set as a persistent **user** environment variable (Task 1) and re-applied by `tasks.py` only when not already set, so a QA clone can point at its own venv. Run project commands through `tasks.py`; a bare `uv run` without the variable would create `.venv` inside OneDrive.
- Neon URLs in `.env` must be the **direct** connection strings (host without `-pooler`): DDL and session state don't work through PgBouncer transaction mode.
- Owner role = the Neon-provided owner (its real name is recorded in `docs/security/permissions.md`); the design calls it `relay_owner`.
- Every task ends by updating `docs/HANDOFF.md` (done, next, open issues) before its commit.
- Package code in `services/relayops/`; import name `relayops`.
- SQLAlchemy Core with bound parameters only; no string-built SQL except static DDL in migrations.
- No runtime process connects as the owner role. Only Alembic and `scripts/neon_probe.py` do.
- Roles (design §6.8): `relay_app`, `relay_readonly`, `relay_tools`, `relay_approver` (LOGIN, password from `.env`), `relay_executor` (NOLOGIN). Owner = the Neon-provided owner role.
- Migrations drop tables, never roles (roles are shared by `relayops` and `relayops_test` on the Neon branch).
- Unit tests: no network, no DB. Integration tests: `@pytest.mark.integration`, only against `relayops_test`.
- Secrets only in `.env` (gitignored); `.env.example` lists every key with an empty value.
- Line endings LF in the repo (`.gitattributes`).
- Only the lead commits; Conventional Commits; trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Neon cold start:** the first connection after idle can take seconds. Engine uses `pool_pre_ping=True` and a `connect_timeout` of 10 s; `/health` must report `degraded`, not hang or crash (Task 6 test).
2. **Missing or partial `.env`:** a clear error naming the missing key, not a stack trace from deep inside SQLAlchemy (Task 3 test).
3. **No `.env` at all, or no test DB configured:** integration tests are *skipped with a reason* (never a collection crash), so fresh clones still pass `check` (Task 5 conftest tests).
4. **Migrating the wrong database:** `migrate` must name its target explicitly (`--target dev|test`); integration fixtures only ever use the test URL (Task 2 + Task 5 tests).
5. **Path with spaces** (`...\Fun Project\...`): every subprocess call in `tasks.py` uses argument lists, never shell strings (Task 2 test).

---

### Task 1: Toolchain and package skeleton — owner: lead

**Files:**
- Create: `pyproject.toml`, `.python-version`, `uv.lock`, `.gitattributes`, `services/relayops/__init__.py`, `services/relayops/py.typed`, `tests/__init__.py`, `tests/unit/test_package.py`

**Interfaces:**
- Produces: importable `relayops` with `__version__: str = "0.1.0"`; ruff, mypy, pytest configured in `pyproject.toml`; pytest marker `integration` registered.

- [ ] **Step 1:** Install uv (official Windows installer, `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`; it lands in `~/.local/bin`, so restart shells), then `uv python install 3.12`, then `setx UV_PROJECT_ENVIRONMENT C:\Users\hardi\.relayops\venv`. Verify in a new shell: `uv --version`, `uv python find 3.12`, `echo $env:UV_PROJECT_ENVIRONMENT`.
- [ ] **Step 2: Write the failing test** `tests/unit/test_package.py`:
  ```python
  def test_package_exposes_version():
      import relayops
      assert relayops.__version__ == "0.1.0"
  ```
- [ ] **Step 3:** `pyproject.toml`: build backend hatchling with `[tool.hatch.build.targets.wheel] packages = ["services/relayops"]`; `requires-python = ">=3.12,<3.13"`; runtime deps `fastapi, uvicorn, pydantic, pydantic-settings, sqlalchemy, psycopg[binary], alembic` (`pgvector` Python package waits for Phase 4); dev group `pytest, ruff, mypy, httpx`. ruff: line-length 100, rules `E,F,I,B,UP,SIM`. mypy: `strict = true`, `files = ["services", "tests", "scripts", "tasks.py"]`. pytest: `testpaths = ["tests"]`, `markers = ["integration: needs the Neon test database"]`. `.gitattributes`: `* text=auto eol=lf`.
- [ ] **Step 4:** `uv sync` (the user env var from Step 1 points it at the external venv; confirm no `.venv` appears in the repo), then `uv run pytest tests/unit/test_package.py -v` → FAIL before `__init__.py` exists, PASS after adding `__version__`.
- [ ] **Step 5:** `uv run ruff check . && uv run mypy` → clean. Commit `chore: python toolchain and package skeleton`.

### Task 2: `tasks.py` command runner — owner: Codex → lead review

**Files:**
- Create: `tasks.py`, `tests/unit/test_tasks.py`

**Interfaces:**
- Produces: `build_parser() -> argparse.ArgumentParser`; `plan_commands(args: argparse.Namespace) -> list[list[str]]` (pure: returns the subprocess argv lists, does not run them); `build_env(base: dict[str, str]) -> dict[str, str]`; `main(argv: list[str] | None = None) -> int`.
- Commands: `setup`, `lint`, `format`, `typecheck`, `test [--unit | --integration]`, `check`, `db-roles --target {dev,test}`, `migrate --target {dev,test}`, `db-check`, `demo`.

- [ ] **Step 1: Write failing tests** (one behaviour each):
  - `test_check_runs_format_check_lint_typecheck_then_tests`: `plan_commands(parse(["check"]))` → four argv lists in that order: `ruff format --check`, `ruff check`, `mypy`, `pytest`.
  - `test_existing_venv_env_var_wins`: `build_env({"UV_PROJECT_ENVIRONMENT": "X"})["UV_PROJECT_ENVIRONMENT"] == "X"`.
  - `test_setup_generates_env_with_random_role_passwords` (tmp dir): `write_env_if_absent(example, target)` creates `.env` from `.env.example` with the four `RELAYOPS_RELAY_*_PASSWORD` values filled by `secrets.token_urlsafe(32)` (distinct, ≥ 40 chars); a second call leaves an existing `.env` byte-identical.
  - `test_unit_flag_excludes_integration`: `test --unit` argv contains `"-m"` followed by `"not integration"`.
  - `test_migrate_requires_target`: `parse(["migrate"])` raises `SystemExit`.
  - `test_migrate_passes_target_to_alembic`: `migrate --target test` argv contains `"-x"` and `"target=test"`.
  - `test_commands_are_lists_not_shell_strings`: every planned command is a `list[str]` and none contains a space-joined compound like `"ruff check"` as one element.
  - `test_env_sets_external_venv_when_unset`: `build_env({})["UV_PROJECT_ENVIRONMENT"]` ends with `.relayops\venv` (or `/.relayops/venv`).
- [ ] **Step 2:** Run `uv run pytest tests/unit/test_tasks.py -v` → FAIL (module missing).
- [ ] **Step 3:** Implement with stdlib only (`argparse`, `subprocess`, `os`, `pathlib`, `secrets`). Every command is `["uv", "run", ...]`. `build_env` sets `UV_PROJECT_ENVIRONMENT` = `Path.home() / ".relayops" / "venv"` only if absent. `setup` = `uv sync` + `write_env_if_absent(Path(".env.example"), Path(".env"))`. `db-roles` = `uv run python -m relayops.db.roles --target <t>`. `db-check` = `uv run python -m relayops.db.check`. `demo` = `uv run python -m relayops.demo.phase1`.
- [ ] **Step 4:** Tests PASS; `python tasks.py lint` runs from PowerShell and Git Bash.
- [ ] **Step 5:** Lead reviews diff; commit `feat: tasks.py command runner`.

### Task 3: Settings and logging — owner: junior-dev

**Files:**
- Create: `services/relayops/core/__init__.py`, `services/relayops/core/config.py`, `services/relayops/core/logging.py`, `.env.example`, `tests/unit/test_config.py`

**Interfaces:**
- Produces:
  - `class Settings(BaseSettings)`: `owner_database_url: SecretStr`, `test_owner_database_url: SecretStr | None = None`, `relay_app_password`, `relay_readonly_password`, `relay_tools_password`, `relay_approver_password: SecretStr`, `log_level: str = "INFO"`. Reads `.env`, env prefix `RELAYOPS_`.
  - `load_settings(env_file: str | None = ".env") -> Settings` — raises `ConfigError(message)` naming the missing keys.
  - `role_url(base_url: str, role: str, password: str) -> str` — same host/db, different credentials (via `sqlalchemy.engine.make_url(...).set(...)`), driver forced to `postgresql+psycopg`.
  - `setup_logging(level: str) -> None` — one stdlib `logging` config, format `%(asctime)s %(levelname)s %(name)s %(message)s`.

- [ ] **Step 1: Write failing tests:**
  - `test_missing_owner_url_raises_config_error_naming_key`: empty env → `ConfigError` whose message contains `RELAYOPS_OWNER_DATABASE_URL`.
  - `test_role_url_swaps_credentials_keeps_host_and_db`: `role_url("postgresql://own:pw@ep-x.neon.tech/relayops?sslmode=require", "relay_app", "s3cret")` → username `relay_app`, password `s3cret`, host `ep-x.neon.tech`, database `relayops`, query keeps `sslmode=require`, drivername `postgresql+psycopg`.
  - `test_settings_repr_hides_secrets`: `"s3cret" not in repr(settings)`.
  - `test_env_example_lists_every_settings_field`: each field name, upper-cased with prefix, appears in `.env.example`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS; `python tasks.py check` clean.
- [ ] **Step 5:** Lead reviews; commit `feat: settings and logging`.

### Task 4: Engine, db-check and Neon capability probe — owner: user + lead

**Files:**
- Create: `services/relayops/db/__init__.py`, `services/relayops/db/engine.py`, `services/relayops/db/check.py`, `scripts/neon_probe.py`, `tests/unit/test_engine.py`, `reports/phase1/neon_probe.txt` (output)

**Interfaces:**
- Produces: `create_engine_for(url: str) -> sqlalchemy.Engine` (`pool_pre_ping=True`, `connect_args={"connect_timeout": 10}`); `ping(engine: Engine) -> None` (runs `SELECT 1`, raises `DatabaseUnavailable` on failure).

- [ ] **Step 1 (user):** In Neon create project + databases `relayops` and `relayops_test`. Run `python tasks.py setup` (it writes `.env` with generated role passwords), then paste the two **direct** (non-pooler) owner connection strings into `.env` (not into chat).
- [ ] **Step 2: Write failing unit tests:** `test_create_engine_passes_connect_timeout` (monkeypatch `sqlalchemy.create_engine`, assert it receives `pool_pre_ping=True` and `connect_args={"connect_timeout": 10}`); `test_ping_wraps_driver_errors` (fake engine whose `connect()` raises `sqlalchemy.exc.OperationalError` → `DatabaseUnavailable`; no real network).
- [ ] **Step 3:** Implement `engine.py`; `check.py` prints server version and `SELECT extversion FROM pg_extension WHERE extname='vector'` (or "not installed") for dev and test owner URLs.
- [ ] **Step 4:** `scripts/neon_probe.py` (lead, owner URL of **test** DB) verifies and prints PASS/FAIL for each, **after** `REVOKE CREATE ON SCHEMA public FROM PUBLIC` (the conditions 0001 creates): `CREATE EXTENSION IF NOT EXISTS vector`; create a throwaway LOGIN role with a `token_urlsafe(32)` password and connect as it (records Neon's password-strength behaviour); check that SQL-created role is **not** a member of `neon_superuser`; create a NOLOGIN role, grant it CREATE on a probe schema, `ALTER FUNCTION ... OWNER TO` it for a `SECURITY DEFINER` function, and call that function from the LOGIN role; create a statement-level `BEFORE TRUNCATE` trigger; INSERT into a `GENERATED ALWAYS AS IDENTITY` table as the LOGIN role with only INSERT granted. Cleans up everything it created. Output saved to `reports/phase1/neon_probe.txt`.
- [ ] **Step 5:** All probe items PASS → continue. **Any FAIL → stop and bring it to the user**; design §6 depends on these.
- [ ] **Step 6:** Commit `feat: engine, db-check and Neon capability probe`.

### Task 5: Role bootstrap + migration 0001 (append-only audit) — owner: **lead** (safety-critical)

**Files:**
- Create: `services/relayops/db/roles.py`, `alembic.ini`, `database/migrations/env.py`, `database/migrations/script.py.mako`, `database/migrations/versions/0001_audit_events.py`, `tests/conftest.py`, `tests/integration/conftest.py`, `tests/integration/test_roles.py`, `tests/integration/test_audit_append_only.py`, `tests/unit/test_integration_skip.py`, `tests/unit/test_roles_sql.py`

**Interfaces:**
- Consumes: `load_settings`, `ConfigError`, `role_url`, `create_engine_for`.
- Produces:
  - `roles.py`: `RUNTIME_LOGIN_ROLES = ("relay_app", "relay_readonly", "relay_tools", "relay_approver")`; `role_statements(passwords: dict[str, str]) -> list[psycopg.sql.Composed]` (pure); `ensure_roles(owner_url: str, passwords: dict[str, str]) -> None` — creates each LOGIN role if absent, **always** runs `ALTER ROLE ... PASSWORD` so `.env` changes apply, creates `relay_executor` NOLOGIN, revokes `CREATE ON SCHEMA public FROM PUBLIC`, grants `USAGE ON SCHEMA public` to runtime roles. Identifiers via `psycopg.sql.Identifier`, passwords via `psycopg.sql.Literal`; nothing passes through argv or `alembic --sql`. CLI: `python -m relayops.db.roles --target dev|test` (`tasks.py db-roles`).
  - Table `audit_events(id bigint GENERATED ALWAYS AS IDENTITY PK, occurred_at timestamptz NOT NULL DEFAULT now(), run_id uuid NULL, actor text NOT NULL, event_type text NOT NULL, payload jsonb NOT NULL DEFAULT '{}')`, index `(run_id, occurred_at)`.
  - Fixtures `role_engine(role: str) -> Engine` and session-scoped `migrated_test_db`.
  - `integration_skip_reason() -> str | None` in `tests/conftest.py`: returns a reason if `load_settings` raises `ConfigError` or `test_owner_database_url` is unset; `pytest_collection_modifyitems` skips `integration` items with that reason.
- `env.py` requires `-x target=dev|test` (refuses otherwise) and **builds the engine directly** from settings (no `config.set_main_option`, which breaks on `%` in URL-encoded passwords).
- Grants follow design §6.8: `audit_events` — `SELECT, INSERT` to `relay_app`, `relay_tools`, `relay_approver` (approver logs its approvals in the same transaction; design §6.8 updated to say so); **no** privileges for `relay_readonly`.

- [ ] **Step 1: Write failing tests.** Every negative test first proves the connection works (a successful `SELECT 1`, or a successful INSERT for writer roles) on the same connection, then asserts the exact failure:
  - Unit `test_roles_sql.py`: `test_role_statements_quote_identifiers_and_passwords` (rendered with a fake connection's `as_string`, a password containing `'` is escaped, never interpolated raw); `test_role_statements_always_alter_password`.
  - Unit `test_integration_skip.py`: `test_skip_reason_when_no_env_file` (tmp cwd, no `.env`) and `test_skip_reason_when_test_url_missing`.
  - Integration `test_roles.py`: `test_each_login_role_can_connect`; `test_executor_role_cannot_login`; `test_runtime_roles_are_not_superuser_or_createrole` (from `pg_roles`).
  - Integration `test_audit_append_only.py`, parametrised over `relay_app, relay_tools, relay_approver`: `test_role_can_insert_audit_event`; `test_role_cannot_update_audit_event`, `test_role_cannot_delete_audit_event`, `test_role_cannot_truncate_audit_events` — each asserts SQLSTATE `42501` (`exc.orig.sqlstate == "42501"`).
  - `relay_readonly`: `test_readonly_cannot_select_audit` and `test_readonly_cannot_insert_audit` → `42501`.
  - Owner: `test_owner_update_blocked_by_trigger`, `test_owner_delete_blocked_by_trigger`, `test_owner_truncate_blocked_by_trigger` → error message contains `audit_events is append-only`.
- [ ] **Step 2:** Run `python tasks.py test` → unit FAIL; integration FAIL (no roles/table).
- [ ] **Step 3:** Implement `roles.py`; run `python tasks.py db-roles --target test` and `--target dev`.
- [ ] **Step 4:** Write migration 0001: `CREATE EXTENSION IF NOT EXISTS vector`; `audit_events`; function `reject_audit_change()` raising `'audit_events is append-only'`; `BEFORE UPDATE OR DELETE ... FOR EACH ROW` and `BEFORE TRUNCATE ... FOR EACH STATEMENT` triggers; `REVOKE ALL ON audit_events FROM PUBLIC`; grants above. Downgrade drops triggers, function, table — **not roles**.
- [ ] **Step 5:** `migrated_test_db` fixture: `ensure_roles` on test, then `alembic -x target=test downgrade base` and `upgrade head` once per session. Run `python tasks.py test` → all PASS. `python tasks.py migrate --target dev` → succeeds.
- [ ] **Step 6:** Update design §6.8 table (approver audit INSERT); HANDOFF; commit `feat: role bootstrap and append-only audit_events`.

### Task 6: FastAPI app with `/health` — owner: junior-dev

**Files:**
- Create: `services/relayops/api/__init__.py`, `services/relayops/api/app.py`, `services/relayops/api/main.py`, `tests/unit/test_health.py`, `tests/integration/test_health_db.py`

**Interfaces:**
- Consumes: `ping`, `DatabaseUnavailable`, `load_settings`, `role_url`, `create_engine_for`.
- Produces: `create_app(db_ping: Callable[[], None]) -> FastAPI` with `/health` as a sync `def` (the blocking ping runs in FastAPI's threadpool, not the event loop); `main.py` exposes `build_app() -> FastAPI` that loads settings and builds the `relay_app` engine — no module-level app or engine. Run: `uvicorn --factory relayops.api.main:build_app`.

- [ ] **Step 1: Write failing tests:** `test_health_ok_when_db_pings` → 200 `{"status": "ok", "db": "ok"}`; `test_health_degraded_when_db_unavailable` (fake ping raises `DatabaseUnavailable`) → 503 `{"status": "degraded", "db": "unavailable"}`; integration `test_health_against_neon_as_relay_app` → 200.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS; `python tasks.py check` clean.
- [ ] **Step 5:** Lead reviews; commit `feat: FastAPI app with health endpoint`.

### Task 7: Phase 1 demo — owner: lead

**Files:**
- Create: `services/relayops/demo/__init__.py`, `services/relayops/demo/phase1.py`

**Interfaces:**
- Consumes: settings, `role_url`, `create_engine_for`. Targets the **dev** DB.

- [ ] **Step 1:** `python -m relayops.demo.phase1` prints, in order: insert an audit event as `relay_app` → ✓ with id; UPDATE as `relay_app` → blocked with the DB error message; DELETE → blocked; TRUNCATE → blocked; INSERT as `relay_readonly` → permission denied. Exit code 0 only if every expectation held.
- [ ] **Step 2:** Run `python tasks.py demo` → all five lines as expected, exit 0. Save output to `reports/phase1/demo.txt`.
- [ ] **Step 3:** Commit `feat: phase 1 demo`.

### Task 8: Technical specification documents — owner: lead (ERD, permissions, agent state) + Codex (API, MCP) → architect review

**Files:**
- Create: `docs/architecture/overview.md`, `docs/architecture/erd.md`, `docs/architecture/agent-state.md`, `docs/architecture/mcp-tools.md`, `docs/api/contracts.md`, `docs/security/permissions.md`

**Content each must contain (from design; no new decisions without flagging them):**
- `overview.md`: system + agent graph Mermaid (design §5), process → role map.
- `erd.md`: Mermaid `erDiagram` for all 18 tables (design §7 list), every column with type and nullability, PK/FK, CHECKs (statuses, rails, amount > 0 paise, `merchant`, `reverses_transaction_id`), unique/partial indexes from design §6.4, transfer status transitions.
- `agent-state.md`: LangGraph state fields with types; per node: inputs, outputs, side effects, allowed tools, failure transition (design §5 "Pause, resume and failure rules").
- `mcp-tools.md`: for each of the 10 tools — Pydantic input and output models (fields + types), which role it runs as, customer scoping, allow-list stage; resources and prompts.
- `contracts.md`: every endpoint in design §11 with request/response Pydantic shapes and status codes.
- `permissions.md`: role × table grant matrix, approval matrix (design §6), the execute function's checks in order, threat list with the mitigating control, demo-identity caveat.

- [ ] **Step 1:** Lead drafts ERD, permissions, agent-state; Codex drafts `contracts.md` and `mcp-tools.md` from a task card containing design §5, §6, §11.
- [ ] **Step 2:** Verify Mermaid renders: `npx -y @mermaid-js/mermaid-cli -i <file>.md -o <scratch>/out.md` (or VS Code preview) → no parse errors.
- [ ] **Step 3:** `senior-architect` reviews the six documents against the design; lead resolves BLOCKING items.
- [ ] **Step 4:** Commit `docs: technical specification`.

### Task 9: Decision records, backlog, README, CI — owner: Codex drafts → lead edits

**Files:**
- Create: `docs/decisions/0001-modular-monolith.md` … `0007-react-in-phase-7.md` (topics: modular monolith, Neon, OpenAI + LLMClient, agent approach B, SQLAlchemy Core, tasks.py over make, React in Phase 7, plus `0008-execute-as-db-function.md`), `docs/backlog.md`, `README.md`, `.github/workflows/ci.yml`

- [ ] **Step 1:** ADRs use the format: Context / Decision / Alternatives / Consequences, ≤ 1 page each, facts only from the design.
- [ ] **Step 2:** `backlog.md`: Phases 2–9 as issue-sized items, each with acceptance criteria copied from design §15.
- [ ] **Step 3:** `README.md`: what RelayOps is, status ("Phase 1 — no results yet"), prerequisites, `python tasks.py setup / check / demo`, link to design. **No metrics.**
- [ ] **Step 4:** `ci.yml`: on push/PR — `astral-sh/setup-uv`, `uv sync`, ruff format check, ruff, mypy, `pytest -m "not integration"`; second job with service `pgvector/pgvector:pg<N>` where `<N>` = Neon's major version from `db-check`. That job first creates a **non-superuser** owner role (as Neon has), then runs `db-roles`, migrations and integration tests as that owner. Validate syntax with `uvx check-jsonschema --builtin-schema vendor.github-workflows .github/workflows/ci.yml` → ok. (Not executed until a GitHub repo exists.)
- [ ] **Step 5:** Commit `docs: ADRs, backlog, README and CI workflow`.

### Task 10: Phase 1 review gate — owner: lead

- [ ] **Step 1:** `qa-functional`: clone repo into scratchpad with its own `UV_PROJECT_ENVIRONMENT` (scratch path, so the main venv is untouched). Run twice: (a) no `.env` → `setup` + `check` pass with integration tests skipped; (b) with a copy of the real `.env` → `check` runs integration tests and passes, `demo` passes. PASS/FAIL table against the acceptance list.
- [ ] **Step 2:** `qa-adversarial`: audit tampering per role (UPDATE/DELETE/TRUNCATE/ALTER/DISABLE TRIGGER), role escalation (`SET ROLE`, `GRANT`), secrets in git history and logs, `.env` handling.
- [ ] **Step 3:** `senior-architect`: review the full Phase 1 diff (`git diff <phase-start>..HEAD`).
- [ ] **Step 4:** Lead fixes BLOCKING findings (re-run `python tasks.py check`), files the rest in `docs/backlog.md`, updates `docs/HANDOFF.md`, commits.
- [ ] **Step 5:** Report to user: built / verified (test counts from real output) / how to run / limitations. **Stop for approval.**

## Phase 1 acceptance

- Fresh clone without `.env`: `python tasks.py setup` and `check` pass (format, lint, mypy clean; unit tests pass; integration tests skipped with a reason).
- With `.env` pointing at Neon: `check` runs and passes the integration tests too.
- `python tasks.py db-check` shows Postgres and pgvector versions for dev and test.
- `reports/phase1/neon_probe.txt` all PASS; `reports/phase1/demo.txt` shows every tamper attempt blocked.
- Six spec documents + eight ADRs + backlog + README + CI file committed; architect has no open BLOCKING items.

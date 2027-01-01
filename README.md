# RelayOps

RelayOps is a portfolio and learning project for an AI operations platform used by the support team of a fictional Indian digital bank. It investigates support tickets using intent classification, policy retrieval and backend tools, with human approval required for state-changing actions. It is an operations workflow, not a chatbot.

**Status:** Phases 1 to 8 of 9 are done. The Docker setup is not built yet. The agent has not been run with a real language model, only with scripted ones.

| Part | State |
|---|---|
| Database, scoped roles, append-only audit trail | Done |
| Synthetic bank data (1,010 customers, 8,854 transactions) | Done |
| Intent classifier, `POST /classify` | Done |
| Policy retrieval with refusal and checked citations | Done; answers from a real model are not evaluated yet |
| MCP server with customer-scoped tools, audit of every call | Done |
| Human approval enforced by the database | Done |
| Agent: investigate, decide by rules, propose, wait for approval, execute, reply | Done, with scripted models |
| Support console: tickets, approvals, operations, saved evaluations | Done; there is no login |
| Agent evaluation: scenarios, attacks, failures, classifier errors | Done, with a scripted language model |
| Deployment | Phase 9, see the [backlog](docs/backlog.md) |

## Results so far

The first two were reproduced on 2026-12-30 from fresh downloads. The original and the new reports are kept side by side.

- **Intent classification** (BANKING77 test set, fine-tuned MiniLM): macro F1 0.923 in both runs. On ten hand-written bank tickets the workflow was right for 9 in the first run and 7 in the second. [Comparison](reports/phase3/README.md)
- **Policy retrieval** (24 answerable test questions, hybrid with reranking): Recall@5 0.938, MRR 0.910, nDCG@5 0.882. The questions were written by the policies' author, so treat these as an upper bound. [Comparison](reports/phase4/README.md)
- **Agent** (34 scenarios, scripted language model): 29 pass with the trained classifier, 33 if the intent is right, and none was unsafe. 12 of 13 attacks were held; the other lets a false statement about policy through, but no action. [What was measured, and what was not](reports/phase8/README.md)
- **Known limits:** no real language model has been run. The word lists for lost or stolen cards miss 15 of 50 and 33 of 60 sentences in two unseen sets, so a card unblock also needs a fixed confirmation from the customer, and the person who approves must read the messages. On 80 hand-written Indian bank tickets the workflow was right for 60.0%, against 96.7% on the public test set. [Error analysis](reports/phase8/intent_errors.md)

## The approval gate

Money moves only through one database function, and only after a person has approved that exact action. The process that serves the tools cannot write transactions, approvals or proposal statuses. The function checks the approval, its expiry, the amount, the supervisor limit, KYC and ownership under a lock, and a second call returns the first result. [Rules](docs/security/permissions.md), [demo output](reports/phase5/demo.txt), [MCP Inspector run](reports/phase5/mcp_inspector.md).

To see it, after the quick start:

```text
python tasks.py rag-models
python tasks.py demo-approval
```

## The agent

A ticket goes through fixed steps. A model reads the details and picks read-only lookups, at most six. Tested rules in code then decide: answer, ask, escalate, or propose an action that a person must approve. The run is saved after every step, so it survives a restart while it waits. Words in a ticket can stop an action but never cause one. [How it works](docs/architecture/agent-state.md).

To see the example ticket go from message to approved reversal, with a restart in between (needs the trained intent model and `rag-models`):

```text
python tasks.py demo-agent
```

It uses an offline stand-in for the language model, so it costs nothing. [Saved run and what it shows](reports/phase6/README.md).

To work on tickets yourself, use the console below, or run `python tasks.py api` and open `/docs`. `RELAYOPS_LLM_PROVIDER=offline` is the setting in `.env.example`; `openai` uses a paid model. There is no login: anyone who can reach the API can approve, so keep it on your machine.

## The support console

![Approving a proposal](reports/phase7/approval-1-before.png)

Staff search the ticket queue, start an investigation, follow each step with its tool calls and policy sections, and approve or reject what the agent proposes. Operations shows totals of recorded runs; Evaluations shows the saved reports. Customers and tickets are generated demo data; the numbers about runs are measured. [More pictures and the run behind them](reports/phase7/README.md).

After the quick start, with [Node.js](https://nodejs.org/) 22:

```text
python tasks.py web-setup
python tasks.py api          # first terminal
python tasks.py web-dev      # second terminal, then open http://localhost:5173
```

You choose which staff member you are. That is a demo shortcut, not a login, so keep both servers on your machine. Starting investigations needs the trained intent model and `rag-models`.

If your copy lies in a synchronised folder such as OneDrive, exclude `apps/web/node_modules` from the synchronisation.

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
python tasks.py rebuild-db --target dev --yes
python tasks.py ingest-policies --target dev --embedder minilm
python tasks.py check
python tasks.py demo
```

`rebuild-db` drops and reloads every table except the audit trail, so point it only at a database you can lose. It also empties the policy tables, so run `ingest-policies` after it.

`/classify` answers 503 until a model is trained: run `python tasks.py data-download`, then `python tasks.py train-intent`.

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
| `python tasks.py rebuild-db --target dev --yes` | Drop, migrate and reload the fixture data. |
| `python tasks.py ingest-policies --target dev --embedder minilm` | Chunk, embed and store the policy documents. Downloads the model on first use. |
| `python tasks.py eval-rag` | Re-run the retrieval evaluation. Overwrites `reports/phase4/retrieval_comparison.*` and `rag_config.json`, and re-ingests both databases. With `--report-dir DIR` it writes the report there, keeps the saved files and leaves the development database alone. |
| `python tasks.py data-download` | Download the pinned training datasets. |
| `python tasks.py train-intent` | Train, compare and select the intent model. Without a GPU add `--allow-cpu` (about an hour on 4 cores). `--report-dir DIR` keeps the saved report. |
| `python tasks.py db-check` | Run database checks. |
| `python tasks.py eval-agent [--runs N]` | Evaluate the agent on the scenarios and attacks. Rebuilds the **test** database and overwrites `reports/phase8/agent_scenarios.*`; `--report-dir DIR` writes elsewhere. Costs nothing: the language model is scripted. |
| `python tasks.py eval-intent` | Error analysis of the trained classifier. Trains nothing that is served. |
| `python tasks.py eval-stateset` | List which Stateset conversations fit this bank. |
| `python tasks.py demo` | Run the Phase 1 demo. |
| `python tasks.py rag-models` | Download the embedding and reranker models. The MCP server never downloads them itself. |
| `python tasks.py mcp-server` | Run the MCP server over stdio, for MCP Inspector or another client. |
| `python tasks.py demo-approval` | Propose, approve and execute one reversal on the development database. Runs once per `rebuild-db`. |
| `python tasks.py demo-agent` | Run the example ticket through the agent on the development database. Runs once per `rebuild-db`. `--report FILE` saves the output. |
| `python tasks.py api` | Run the API with uvicorn. |
| `python tasks.py web-setup` | Install the console's locked packages. `--browser` also downloads Chromium for the browser tests. |
| `python tasks.py web-dev` | Run the console on port 5173, in front of the API on port 8000. |
| `python tasks.py web-check` | Formatting, lint, types, component tests and build of the console. |
| `python tasks.py web-e2e` | Browser tests against the real API. Rebuilds the test database. |
| `python tasks.py web-types` | Renew the console's types after an API change. |

## Run the API

```text
python tasks.py api
```

Use `python tasks.py api`, not bare `uv run`, which would create a `.venv` inside the project.

## Project documentation

- [Design specification](docs/superpowers/specs/2026-11-22-relayops-design.md)
- [Architecture overview](docs/architecture/overview.md)
- [Database ERD](docs/architecture/erd.md)
- [API contracts](docs/api/contracts.md)
- [MCP tools](docs/architecture/mcp-tools.md)
- [Agent state](docs/architecture/agent-state.md)
- [Permissions and security](docs/security/permissions.md)
- [Decision records](docs/decisions/)
- [Backlog](docs/backlog.md)

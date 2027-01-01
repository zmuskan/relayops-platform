# Architecture overview

RelayOps is a modular monolith: one Python package (`services/relayops`) with one folder per responsibility, a React console (`apps/web`), and Postgres on Neon. Full design: `docs/superpowers/specs/2026-11-22-relayops-design.md`.

## System

```mermaid
flowchart LR
  UI[React + TypeScript UI] --> API[FastAPI backend]
  API --> AG[LangGraph agent]
  API --> CLS[Intent service]
  AG --> CLS
  AG --> RAG[RAG service]
  AG --> MC[MCP client + allow-list guard]
  MC -- stdio --> MS[MCP server]
  MS --> DB[(Neon Postgres + pgvector)]
  RAG --> DB
  API --> DB
  AG --> LLM[OpenAI API via LLMClient]
  CLS -.-> MLF[MLflow, local]
```

## Agent graph

```mermaid
flowchart TD
  T[ticket] --> U[understand]
  U --> C[classify]
  C -->|uncertain, no transaction named| CL[ask what it is about]
  C --> R[retrieve policies]
  R --> I[investigate: read-only tools, max 6]
  I --> V[validate: pure rules]
  V -->|info missing| ASK[ask customer]
  V -->|no action| RESP[grounded response]
  V -->|incomplete evidence| E[escalate]
  V -->|action needed| P[propose]
  V -->|escalation rule met| E
  P --> W[wait for approval: interrupt]
  W -->|approved| X[execute: DB function]
  W -->|rejected or expired| E
  X --> RESP
  E --> RESP
  CL --> SAVE[save case + audit]
  ASK --> SAVE
  RESP --> SAVE
```

## Processes and database roles

| Process | Connects as | Notes |
|---|---|---|
| Alembic migrations | `neondb_owner` | only process using the owner |
| `python tasks.py db-roles` | `neondb_owner` | creates roles, re-applies passwords |
| FastAPI + agent (one process) | `relay_app`; approval endpoint uses `relay_approver` | runs execute as background tasks |
| MCP server (child process over stdio) | `relay_tools` | execute only through the DB function |
| RAG retrieval | `relay_readonly` | knowledge tables only |
| Web server for `apps/web` | no database access | sends `/api` to FastAPI; Vite in development, Phase 9 decides for deployment |

Details: `docs/security/permissions.md`.

## Code layout

| Folder | Responsibility | Phase |
|---|---|---|
| `services/relayops/core` | settings, logging, `LLMClient` | 1, 4 |
| `services/relayops/db` | engine, roles, query functions | 1–2 |
| `services/relayops/api` | FastAPI app and routes | 1, 6 |
| `services/relayops/data` | fixture generator, dataset downloads | 2 |
| `services/relayops/ml` | training, evaluation, inference | 3 |
| `services/relayops/ingestion`, `rag` | policy ingestion; retrieval and generation | 4 |
| `services/relayops/mcp_server` | tools, resources, prompts | 5 |
| `services/relayops/agent` | tool gateway + allow-list (5); graph, rules, runs and recovery (6) | 5–6 |
| `services/relayops/evaluation` | scenarios, attacks, error analysis and their reports; runs on the test database, imported by nothing else | 8 |
| `apps/web` | React UI | 7 |
| `database/migrations` | Alembic | 1+ |

Other specs: `erd.md`, `agent-state.md`, `mcp-tools.md`, `../api/contracts.md`, `../security/permissions.md`, `../decisions/`.

# ADR 0001: Modular monolith

## Status

Accepted, 2026-11-22

## Context

RelayOps has distinct API, agent, ML, RAG, MCP and database responsibilities. The project is a learning portfolio, and the design calls for each service folder to communicate through a small typed public module.

## Decision

Build one Python package and one `pyproject.toml` as a modular monolith. Keep service boundaries in the package layout and public modules.

## Alternatives considered

- Microservices: explicitly a non-goal and adds infrastructure beyond the project needs.
- A single undifferentiated module: would not preserve the stated service responsibilities.

## Consequences

One application codebase can be run and tested together, while module boundaries keep responsibilities visible. Deployment remains a single application rather than independently deployed services.

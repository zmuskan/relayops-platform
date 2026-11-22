# ADR 0007: React UI in Phase 7

## Status

Accepted, 2026-11-22

## Context

The project goals include an operations interface for tickets, evidence, approvals and evaluation. Earlier phases use FastAPI `/docs` and MCP Inspector for demos.

## Decision

Build the product UI in Phase 7 with React and TypeScript. Include a ticket inbox, investigation workspace, evidence and citations, approval centre, operations dashboard and evaluation centre.

## Alternatives considered

- Build the UI before backend capabilities: the phase plan puts the UI after MCP and agent orchestration.
- Use FastAPI `/docs` as the product UI: it is the interim demo surface, not the planned product UI.

## Consequences

The first six phases can be demonstrated through API docs and MCP Inspector. The React application is delivered after the underlying workflows and run data exist.

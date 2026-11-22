# ADR 0005: SQLAlchemy Core

## Status

Accepted, 2026-11-22

## Context

The application needs typed, reviewable database access and must not allow model output to become SQL. The design and coding rules call for parameterised queries.

## Decision

Use SQLAlchemy Core as the database access layer, with bound parameters. Keep database access in `relayops.db`.

## Alternatives considered

- Model-generated SQL: explicitly prohibited by the design.
- A different database access layer: not selected by the design, which specifies SQLAlchemy Core.

## Consequences

Queries remain explicit and use bound values. Database access follows one project layer rather than being spread across runtime components.

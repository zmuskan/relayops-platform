# ADR 0002: Neon Postgres

## Status

Accepted, 2026-11-22

## Context

RelayOps needs Postgres and pgvector, with a development database and a separate test database. The project is intended to use a free hosted database during early phases; local Docker Compose is planned for Phase 9.

## Decision

Use Neon Postgres with pgvector for development and tests, with `relayops` and `relayops_test` databases. Use direct, non-pooler connection strings. Phase 9 adds Docker Compose with local Postgres and pgvector.

## Alternatives considered

- Local-only Postgres: the design chooses hosted Neon for the early phases.
- Docker Compose from the start: scheduled for Phase 9 as the reproducible offline option.

## Consequences

Integration tests and the demo depend on network access and may encounter a cold start. Tests use a separate database, and the same SQL is intended to work with the later local setup.

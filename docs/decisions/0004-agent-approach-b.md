# ADR 0004: Fixed stages with investigate-stage tool choice

## Status

Accepted, 2026-11-22

## Context

RelayOps needs agent investigation while keeping policy decisions and state-changing actions controlled by code and database rules. The design compares a fixed pipeline, fixed stages with constrained investigation, and one agent with all tools.

## Decision

Adopt Approach B: fixed graph stages, with model-selected calls only in `investigate`, limited to the read-only stage allow-list and capped at six calls. Code determines policy outcomes and proposed actions.

## Alternatives considered

- Approach A: code picks every tool call; predictable and cheaper, but not real investigation.
- Approach C: one agent with all tools; ruled out because it weakens approval guarantees.

## Consequences

Investigation exhibits more token use and run-to-run variance than Approach A. Safety does not depend on model behaviour: graph stages, allow-lists and database enforcement constrain actions.

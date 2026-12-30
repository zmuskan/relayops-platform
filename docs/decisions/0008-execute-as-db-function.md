# ADR 0008: Execute approved actions in a database function

## Status

Accepted, 2026-11-22

## Context

An application-level approval check alone would leave the state-changing operation dependent on every caller correctly checking approval and preserving the check through execution. The design requires matching, unexpired human approval and transactionally consistent checks alongside the write effects.

## Decision

Implement `execute_approved_action(proposal_id)` as a PostgreSQL `SECURITY DEFINER` function owned by the `NOLOGIN` role `relay_executor`. Grant `relay_tools` only `EXECUTE` on the function for this operation. Inside one transaction, with row locks, the function verifies approval decision and parameter hash, expiry, execution state, supervisor threshold, KYC and reversal status before applying effects. Verify Neon supports ownership by a non-superuser role.

## Alternatives considered

- App-level check followed by application writes: rejected because approval enforcement would depend on application callers and would not put validation and effects in the same database transaction.
- Let the runtime tools role write reversal transactions and proposal status directly: rejected; the design reserves those writes to the executor function.

## Consequences

The database is the enforcement boundary for execution, including calls that do not follow the intended application path. The function needs careful ownership and grants; the executor role has no login, and the runtime tools role cannot directly update proposals or transactions.

## Update, 2026-12-30 (Phase 5)

Implemented in migration 0007 with four changes: `search_path` is `pg_catalog, pg_temp`, not `public`, so a temporary table cannot shadow a real one; expiry uses `clock_timestamp()` after the row lock; refusals are returned, not raised, so their audit events commit; and `record_decision` refuses an approval that execute would refuse. The full check order is in `docs/security/permissions.md`.

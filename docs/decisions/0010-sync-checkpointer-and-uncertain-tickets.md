# 0010 — LangGraph checkpointer and uncertain tickets

**Status:** Accepted, 2027-01-01

## Context
The agent must survive a restart while it waits for approval. LangGraph's Postgres saver creates its tables itself (`setup()`), which needs DDL rights no runtime role has. Its async version needs an event loop that, on Windows, cannot start the MCP server as a child process. Separately, the classifier is uncertain about the flagship ticket, and its best guess changed when the model was retrained.

## Decision
- Use the sync `PostgresSaver` in worker threads. Migration 0008 creates its tables; a test compares them with what the installed library would create.
- `relay_app` gets SELECT, INSERT and UPDATE on `checkpoints` and `checkpoint_writes`, SELECT and INSERT on `checkpoint_blobs`, no DELETE anywhere, and nothing on `checkpoint_migrations`.
- An uncertain prediction selects nothing. If the ticket names a transaction, the recorded status decides; at most a reversal is proposed, always with an escalation.

## Alternatives considered
- Our own state table instead of a checkpointer: we would rebuild interrupt and resume.
- Ask the customer whenever the classifier is uncertain: safe, but the flagship ticket states everything needed.
- Route by the summed confidence per workflow: it also lifts gibberish and off-topic text (backlog P3-R02).

## Consequences
- Upgrading `langgraph-checkpoint-postgres` may need a migration; the comparison test fails first.
- Checkpoints are never pruned. They hold ticket text, like `ticket_messages`.
- One API process per database.

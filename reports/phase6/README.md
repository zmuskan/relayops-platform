# Phase 6: the example ticket, end to end (2027-01-01)

`python tasks.py demo-agent` on a fresh local database, with the real trained intent classifier, the real policy search and the real MCP server process. Only the language model is a stand-in (`offline-rules`): no paid call was made.

- [Output of the run](flagship_ticket.txt)
- [What the database holds afterwards](stored_records.txt), read separately with SQL
- [Classifier used](classifier/intent_comparison.md): fine-tuned MiniLM, seed 1, trained on CPU the same day; test macro F1 0.9234

## What the classifier said

| | |
|---|---|
| Ticket | TKT-9001-3, a failed ₹8,500 transfer that was debited |
| Best guess | `transaction_charged_twice` (workflow `duplicate_charge`), **which is wrong** |
| Confidence | 0.349, below the threshold of 0.676, so marked **uncertain** |

The classifier does not recognise this ticket; the same happened with the 2026-12-30 model. Because it says it is uncertain, the agent ignores the guess: it is not stored as the ticket's intent and does not reach the rules. The bank record (failed, debited, not returned) led to the reversal, and the uncertainty itself was escalated to a person.

## What was checked

| Point | Result |
|---|---|
| Investigation | 4 read-only calls, limit 6 |
| Decision | rule `reversal_due`, from the bank record |
| Before approval | resume refused (409); the run survived an API restart |
| Execution | one credit of ₹8,500, after the approval; a second decision and a second resume refused (409) |
| Citations | three, all current policy sections |
| Records | 13 checkpoints, an audit event for every step, a row for every tool call |

This is one ticket. It shows that the parts work together, not how often the agent is right; that is Phase 8.

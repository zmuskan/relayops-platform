# 0012 — Evaluation results are JSON reports in git, not a table

**Status:** Accepted, 2027-01-01. Replaces the table `evaluation_runs` of design §7 and §12.

## Context
The design planned a table `evaluation_runs`. By Phase 8 every earlier evaluation was saved as a JSON report with a Markdown copy, and the console reads those reports through `GET /evaluations`.

## Decision
- No table and no migration. `reports/phase8/*.json` is the record.
- Each report names its commit, its time, the exact classifier and the exact language model, and says when that model was scripted.
- An evaluation that uses the agent runs on the test database. Development data is never touched.

## Alternatives considered
- The table as designed: nothing would read it, `rebuild-db` would empty it, and it would be a second version of the same numbers.

## Consequences
- A result is reviewed in a pull request like code, and it cannot change afterwards without a commit.
- A new report appears in the console only after it is listed in `relayops/api/evaluations.py`, with its caveats.
- If evaluations ever run on a schedule, a table becomes worth it. Then this decision should be replaced.

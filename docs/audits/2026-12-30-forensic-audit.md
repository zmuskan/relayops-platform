# Forensic audit, 2026-12-30

Audited: `master` `2965f22` and `phase-4` `59099be` of `zmuskan/relayops-platform`, before any change. Phases 5 to 9 start from the "Remaining work" section. "Reproduced" means run during this audit; "historical" means a saved report that was not re-run. The model downloads were blocked at first; section 2 was updated the same day once they worked.

## 1. Repository

| Check | Finding |
|---|---|
| Identity | `zmuskan/relayops-platform`, owned by zmuskan, admin access, default branch `master` |
| Visibility | **Public.** HANDOFF called the repository private |
| Relation to `musu-bot-15/relayops-platform` | GitHub does not record it as a fork (`fork: false`, no parent). It is a separate copy. The other repository was not accessed |
| Branches | `master` and `phase-4` only; neither protected; no pull requests |
| Divergence | `phase-4` = `3643ba1` + 12 commits. `master` = the same base + 1 commit, the handoff docs, also on `phase-4` as `59099be`. A test merge had no conflicts and gave exactly the `phase-4` tree |
| History | Complete back to the first commit, `c256afc`. All commits are by one author, 2026-11-22 to 2026-11-30 |
| Uncommitted or untracked files | None |
| CI | GitHub Actions passed on both branch heads (runs 47858892187 and 47858892141), including integration tests on Postgres 18. The "not yet executed" comment in the workflow was out of date |
| Secrets | Pattern scans of all history found only placeholders. `.env` was never committed |

## 2. What was reproduced

| Check | Result |
|---|---|
| Unit and integration tests at `59099be` | 353 + 162 = 515 passed, 4 deselected. Matches the handoff |
| Ruff, mypy | Clean |
| `rebuild-db --target dev`, twice | Same checksum both times, equal to the committed golden value |
| Migrations | Head `0005`; down and up round trip passes |
| Phase 1 demo | All expectations held |
| BM25 retrieval metrics | Equal to the saved report on both splits, also with independent metric code |
| Model and dataset downloads | All match their pinned revisions and checksums (`reports/downloads-2026-12-30.md`) |
| Vector and reranked retrieval metrics | Equal to the saved report on both splits: Recall@5 0.938, MRR 0.910, nDCG@5 0.882 for the method in use. Plain hybrid differed because of the tie defect in section 4 (`reports/phase4/README.md`) |
| Intent classifier metrics | Retrained from scratch: test macro F1 0.9234 against 0.9229 saved; baselines identical. Scenario tickets 7 of 10 correct against 9 (`reports/phase3/README.md`). No trained model is in the repository; `/classify` returns 503 until `train-intent` runs |

Tests ran on local Postgres 18.7 with pgvector 1.0.0, not on Neon (pgvector 0.8.7).

## 3. Backlog against code

| Item | State | Evidence or gap |
|---|---|---|
| P2-01 schema | Partial | Operational and knowledge tables exist. `agent_runs`, `tool_invocations`, `action_proposals`, `approvals`, `escalations`, `evaluation_runs` do not (planned for Phases 5 and 6) |
| P2-02 fixtures, rebuild | Done | Reproduced. `rebuild-db` empties the policy tables, so run `ingest-policies` after it |
| P2-03 BANKING77 | Done | Download and validation reproduced |
| P2-04 integrity tests | Done | Reproduced |
| P3-01 to P3-03 classifier | Done | Code, tests and metrics reproduced |
| P4-01 corpus and ingestion | Done | 11 documents, 56 chunks |
| P4-02 hybrid retrieval | Done after fixes | Section 4 |
| P4-03 retrieval evaluation | Done | 46 answerable and 10 unanswerable questions |
| P4-04 generation and Ragas | **Not built** | The cited-answer function exists. `eval-rag --with-llm` printed a message and never generated an answer or ran Ragas, although HANDOFF said it would |
| Phases 5 to 9 | Not started | CI exists from Phase 1 and runs |

## 4. Defects found and fixed in Phase 4

| Defect | Fix |
|---|---|
| A running process kept serving a policy from its keyword index after it was superseded | The index is read per query; a query that overlaps an ingestion is refused |
| Retrieval with no chunks was reported as sufficient evidence | No chunks is never sufficient; empty tables raise an error |
| BM25 returned chunks sharing no word with the query, and fusion rewarded them | Such chunks are dropped. Rankings for all 56 evaluation questions are unchanged |
| A customer question could forge a policy excerpt in the prompt | The question is fenced, neutralised, capped and marked untrusted |
| Model failures escaped as raw SDK or JSON errors, able to carry the prompt | One `LLMError` with no prompt or output attached |
| A missing setting printed the database URL and password in the traceback (Phase 1 code) | The underlying error is no longer chained |
| Ingesting an empty folder deleted all policies; two current versions or a document without sections were accepted | The corpus is checked before anything is deleted |
| Four database round trips per query | Three for hybrid, two for vector (`reports/phase4/retrieval_round_trips.md`) |
| An unknown method skipped the refusal threshold; `top_k` below 1 was accepted | Both are errors |
| Fusion ties were ordered by chunk id, which changes on every ingestion, so plain hybrid results were not reproducible | Ties keep a fixed order. The reranked results are unaffected |
| `eval-rag` could only overwrite the saved report and configuration | `--report-dir` writes a rerun elsewhere |
| Phase 3: `data-download` failed without an unpinned Hugging Face endpoint | Label names come from the checksummed file |
| Phase 3: training refused to run without a GPU, while `gpu-check` recommended a flag that did not exist | `train-intent --allow-cpu` |

## 5. Architecture and security findings for later phases

These are conflicts in the design documents. Settle them in the named phase's plan.

| # | Finding | Phase |
|---|---|---|
| A1 | **Refunds cannot link to the original payment.** Trigger `check_reversal` (migration 0004) only allows a credit to point at a `failed` or `reversed` debit, while a refund targets a `completed` one (confirmed on the database). But `execute_approved_action` step 9 relies on that link to detect an earlier refund | 5 |
| A2 | **The card unblock checks omit the block reason.** Policy says a fraud hold is never unblocked, but `permissions.md` checks neither that the card is `blocked` nor why. The database function should allow only `wrong_pin_attempts` | 5 |
| A3 | `get_customer_profile` does not return `blocked_reason`, so the agent cannot tell a PIN block from a fraud hold | 5 |
| A4 | No transaction tool returns `posted_at`, so "debit confirmed" cannot be established for a reversal | 5 |
| A5 | `search_knowledge_base` returns no `sufficient` flag, so the refusal signal is lost | 5 |
| A6 | `rag_config.json` (chosen embedder and threshold) is read by nothing. A factory must build the `Retriever` from it and check the embedder | 5 |
| A7 | Proposals and tool calls reference `agent_runs`, planned for Phase 6. Phase 5 needs that table first | 5 |
| A8 | Runtime roles can create temporary tables and large objects (Postgres defaults) | 5 |
| A9 | **Two clocks.** Fixture dates end on 2026-11-20 and holidays cover October and November 2026 only, but proposal expiry uses the database clock. Policy rules need a fixed demo `now` | 6 |
| A10 | `LLMClient` has no tool calling and returns no token usage. The investigate stage and cost records need both | 6 |
| A11 | Three of the ten scenario tickets, including the flagship one, are classified `uncertain`; one is confidently sent to the wrong workflow (`dispute`). After retraining, four are `uncertain` and two of those get a different, wrong workflow, so the top intent of an uncertain ticket must not route it | 6 |
| A12 | A valid citation proves a chunk was retrieved, not that it supports the answer. Answer text must never drive an action | 6 |
| A13 | Anyone can act as a supervisor (documented demo shortcut). Do not expose the app publicly | 7, 9 |

## 6. Documentation problems

README said Phase 1. HANDOFF, the start prompt and the CI comment pointed to the other repository or to an unused CI. The saved Phase 4 report names a commit that lacks the evaluation code (see `reports/phase4/README.md`). All corrected with this audit, except the reports, which are kept as recorded.

## 7. Remaining work by phase

**Phase 4:** build the generation and Ragas evaluation (P4-04); running it needs spend approval. Re-measure retrieval latency against Neon.

**Phase 5, MCP server and approvals**
1. Plan that settles A1 to A8, then architect review.
2. Migration: `agent_runs`, `tool_invocations`, `action_proposals`, `approvals`, `escalations`, with the exact grants in `permissions.md`.
3. Proposal insert trigger, immutability trigger, partial unique indexes.
4. `record_decision`, `expire_proposals`, `execute_approved_action`, owned by `relay_executor`, with EXECUTE revoked from PUBLIC.
5. MCP server: 10 tools, 3 resources, 2 prompts. Client wrapper: stage allow-list, injected customer ID, audit row for every call, refused ones included.
6. Tests: approval bypass, replay, expiry, hash mismatch, supervisor threshold, KYC, concurrent execution, cross-customer access. Check in MCP Inspector.

**Phase 6, agent**
1. Inspect the installed LangGraph and its Postgres checkpointer; copy its DDL into Alembic and grant only what it needs (P1-C06).
2. Decide the uncertain-ticket route (P3-R02), the demo clock (A9) and the `LLMClient` extension (A10).
3. The 13 nodes, pure `validate` rules, pause and resume, failure handling, run and token records.
4. API: tickets, runs, resume, proposals, decision. SLA due dates (P2-N02).
5. Flagship ticket end to end with a scripted model. A real-model demo needs spend approval.

**Phase 7, frontend:** `apps/web` in React and TypeScript with the five screens. The API contracts have no endpoints for staff, customer context or dashboard totals, so add those first. `GET /tickets` also lacks intent, confidence, priority, assignment and search; the database has no priority or assignment columns.

**Phase 8, evaluation:** `evaluation_runs`, 20 to 30 scenarios, regression suite, injection tests in tickets and policies (P3-R03), failure and restart tests, more unanswerable questions (P4-R03), cost and latency report, Stateset subset. Real-model runs need spend approval.

**Phase 9, release:** Docker Compose, OpenTelemetry, migration and security checks in CI, final documentation and demo script.

**Environment needs:** the download hosts in `reports/downloads-2026-12-30.md` for the datasets, embedder, reranker and classifier base model; an OpenAI key, model name and spend approval for any real-model result.

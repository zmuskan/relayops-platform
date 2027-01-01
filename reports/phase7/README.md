# Phase 7: the support console

`apps/web/scripts/walkthrough.mjs` worked through three tickets in a browser on 1 January 2027, against the real API and a freshly rebuilt local database, with the trained classifier and the real policy search. The language model was the offline stand-in, so nothing was paid. Its record is [walkthrough.json](walkthrough.json); the browser reported no errors.

| Ticket | Classifier | Rules decided | Person | Result |
|---|---|---|---|---|
| TKT-9001-3, failed transfer of ₹8,500 | `transaction_charged_twice`, 0.349: **wrong**, and marked uncertain, so not used | Propose a reversal | Approved | Executed, money returned |
| TKT-9005-1, charged twice | `transaction_charged_twice`, 0.993 | Propose a refund | Rejected | Nothing executed, escalated |
| TKT-9007-1, unknown card payment | `card_payment_not_recognised`, 0.975 | Escalate | – | With a person |

The times on the operations picture are real but are three runs on one computer. The wait for a decision is the script's, not a person's.

| Picture | Shows |
|---|---|
| [tickets.png](tickets.png), [phone-tickets.png](phone-tickets.png) | Ticket queue |
| [ticket-9001.png](ticket-9001.png), [ticket-9007.png](ticket-9007.png) | Workspace: conversation, finding, policies, timeline, customer |
| [approval-1-before.png](approval-1-before.png), [approval-1-after.png](approval-1-after.png) | Approval, then execution |
| [approval-2-before.png](approval-2-before.png), [approval-2-after.png](approval-2-after.png) | Rejection |
| [approvals-history.png](approvals-history.png) | Who decided what |
| [operations.png](operations.png), [evaluations.png](evaluations.png) | Operations and saved evaluations |

To repeat it: `rebuild-db`, `ingest-policies`, then `api` and `web-dev` in two terminals, then `node scripts/walkthrough.mjs <folder>` in `apps/web`.

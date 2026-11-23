---
source_id: POL-LIMITS
version: 1
title: Transfer Limits
effective_date: 2026-04-01
superseded_by_version: null
summary: Lists the simulated transfer limits by rail and explains how support should handle limit questions.
---
# Transfer Limits

## Scope

These limits apply to simulated transfers in Relay Digital Bank. The available rails are UPI, IMPS, and NEFT. Use the transfer record and the customer's verified account context when explaining whether a transfer appears to meet a limit. Do not confuse a limit check with a transfer status check: a transfer can be within a limit and still be pending or fail for another reason.

The limits below are the complete limits stated by this policy. Do not invent a per-month, per-account, or per-recipient threshold. If the requested scenario is not covered, refer the question for policy review.

## UPI limit

UPI is limited to ₹1,00,000 per customer per day. Consider the customer's aggregate UPI transfers for the relevant day, not only the single transfer in the ticket. Ensure the date and customer identity match the bank records. If the available history is incomplete, do not conclude that the customer is below the limit; escalate for review.

Explain the daily nature of the limit plainly. Do not advise the customer to split a transfer or imply that doing so bypasses the policy. If a transfer is rejected or pending, use its status and applicable transfer policy to explain next steps.

## IMPS and NEFT limits

IMPS is limited to ₹5,00,000 per transfer. Compare the requested or recorded transfer amount to this per-transfer limit. This policy does not state an aggregate IMPS daily limit, so support must not invent one.

NEFT has no upper limit under this policy. This statement concerns the upper transfer amount only; it does not promise processing at a particular time or guarantee success. For a pending NEFT transfer, use POL-PENDING-TRANSFER. For a failed transfer with a debit, use POL-FAILED-TRANSFER.

## Evidence and related checks

Use the transaction amount from the bank record rather than an amount quoted only in the customer's message. Check rail, date, and account association. Where multiple records could apply, ask for a safe transaction reference instead of guessing. Never expose full account numbers in a customer reply.

This policy does not authorise a refund, reversal, or card unblock. Those actions require verified KYC and human approval under the applicable current policy. A limit breach alone does not establish that money should be returned.

## Customer communication

Cite POL-LIMITS and its version. Use plain language, mask account numbers to the last 4 digits, and avoid blame. State the specific rail rule that applies and distinguish it from processing status. Do not promise dates or outcomes this policy does not provide. Escalate incomplete evidence or conflicting records.

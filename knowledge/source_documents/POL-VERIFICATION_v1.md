---
source_id: POL-VERIFICATION
version: 1
title: Customer Verification
effective_date: 2026-04-01
superseded_by_version: null
summary: Defines KYC statuses and the verification gate for money-moving actions and card unblocks.
---
# Customer Verification

## Status meanings

The bank records KYC as verified, pending, or rejected. Use the recorded status; do not infer it from documents mentioned in a message or from a prior conversation. Verified means the bank's verification record is complete for this policy gate. Pending means the customer still needs to complete the requested verification. Rejected means the submitted verification did not pass and requires the customer's attention through the bank's supported process.

If no status can be found, treat verification as unconfirmed. Do not describe an unconfirmed customer as verified. Ask a human team to resolve missing or conflicting records.

## Actions limited to verified customers

Money-moving actions and card unblocks only for verified customers. This includes proposed refunds and reversals as well as a card unblock request. A pending or rejected status blocks these actions. Do not create a proposal in the hope that approval will cure an absent verification result.

For verified customers, all state-changing actions still need the human approval required by their governing policy. Verification is a prerequisite, not an approval. The approver must have the proposal and evidence needed to make a decision.

## Customer next steps

When status is pending or rejected, ask the customer to complete verification using the bank's established secure process. Do not ask them to post identity documents or sensitive credentials in a support reply. Explain that the requested action cannot proceed until the bank records verified status. Avoid predicting how long verification will take because this policy gives no completion date.

If the customer believes the recorded status is wrong, route the discrepancy to the verification team. Do not override the status based on a written claim or attachment in a case message.

## Evidence and access

Check the customer record tied to the ticket. Do not use a name or account detail from another case to resolve a mismatch. Record the status and source checked in the case, using only the minimum information needed. Mask account numbers to the last 4 digits in customer-facing messages.

A tool error or missing record means evidence is incomplete. Escalate rather than making a financial or card-state decision. Do not expose internal verification notes beyond what is needed to explain the next step.

## Communication

Cite POL-VERIFICATION and its version. Use plain language and do not blame the customer for an incomplete or rejected status. State what the recorded status means for the requested action and how the customer can continue. Never promise a date that this policy does not give. For related remedy rules, also cite the applicable current policy source and version.

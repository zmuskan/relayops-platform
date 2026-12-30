---
source_id: POL-CARD
version: 1
title: Card Status and Replacement
effective_date: 2026-04-01
superseded_by_version: null
summary: Defines card status handling, safe unblock rules, suspected-fraud escalation, and the replacement fee.
---
# Card Status and Replacement

## Card status checks

Confirm the card record belongs to the verified customer and inspect its current status before advising. A card may be active, blocked, or held for review. Explain only the recorded status. Do not ask the customer to share a full card number or security code in a case message. If the record is missing or inconsistent, stop and escalate for human review.

A card block can have different causes. Record the reason shown by the bank rather than inferring it from the customer's account. A wrong PIN block is distinct from a card held for suspected fraud, and the permitted next step depends on that distinction.

## Wrong PIN attempts

A card blocked for wrong PIN attempts may be considered for an unblock. Confirm the block reason from the card record and verify KYC status. Only customers with verified KYC may have a card unblock considered. If KYC is pending or rejected, ask the customer to complete verification first and do not make a proposal.

Unblocking changes card state. It requires a human approval, and support staff must not represent an unblock proposal as already completed. Explain that the request awaits an approver. If the request is rejected or expires, route it to a human; never create another proposal automatically.

## Suspected fraud hold

A card held for suspected fraud is never unblocked by support agents. Escalate the case to the fraud team for review. Do not propose an unblock, promise that the card will be restored, or advise the customer to continue using it. Share only safe status information approved for customer communication and follow the human team's instructions.

If evidence points to a fraud hold but the card record does not show its reason clearly, treat the evidence as incomplete and escalate. Do not override a hold based on customer urgency or a classifier suggestion.

## Replacement requests

A replacement card carries a ₹200 fee. Waive that fee if the bank is at fault. Establish the replacement reason and any evidence of bank fault before describing the fee. If responsibility is unclear, do not state that the fee definitely applies; send the case for human review. Never add an unlisted fee or make up a delivery date.

A replacement request is separate from an unblock. Explain the available path and any confirmed fee in plain language. Protect card details in notes and replies.

## Communication and records

Cite POL-CARD and its version. Mask account numbers to the last 4 digits, avoid blame, and do not promise dates the policy does not give. Keep a record of the status and reason checked, KYC result, and any escalation. Use POL-VERIFICATION for status meanings and POL-ESCALATION when evidence is incomplete or another escalation trigger applies.

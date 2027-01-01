"""What a customer is told about policy: fixed sentences, written and reviewed by people.

The stored policies are instructions to staff, so their text is not sent. A model's text is not
sent either: no filter can tell that a harmless-looking sentence about policy is false
(decision 0013). Each answer holds the digest of the section it was checked against. When the
stored section differs in any way, the answer is not used and staff reply instead.

To change one: compare it with the section, then set `section_sha256` to `digest(content)`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256

from relayops.rag.generate import Citation
from relayops.rag.retrieve import RetrievedChunk


@dataclass(frozen=True)
class PolicyAnswer:
    section_sha256: str
    text: str


def digest(content: str) -> str:
    return sha256(content.encode()).hexdigest()


def answer_for(chunks: Sequence[RetrievedChunk]) -> tuple[Citation, str] | None:
    """The fixed answer for the best-ranked section, if it has one and is unchanged.

    Never a lower-ranked one: in tests most of those were about something else.
    """
    if not chunks:
        return None
    best = chunks[0]
    section = Citation(best.source_id, best.version, best.section)
    answer = ANSWERS.get(section)
    if answer is None or answer.section_sha256 != digest(best.content):
        return None
    return section, answer.text


ANSWERS: dict[Citation, PolicyAnswer] = {
    Citation("POL-CARD", 1, "Wrong PIN attempts"): PolicyAnswer(
        "624f7611c806f3edf54a324dff193dc78a5bd98e429856e5af23e129f7be93be",
        "A card that was blocked after wrong PIN attempts can be considered for an unblock."
        " The customer's identity verification must be complete, and a member of staff must"
        " approve the unblock.",
    ),
    Citation("POL-CARD", 1, "Suspected fraud hold"): PolicyAnswer(
        "41e9a2a09c224a2ba6336285f174afe1428963b873b31726706b9c9346bee81b",
        "A card that is held for suspected fraud is reviewed by the fraud team. Support "
        "cannot unblock it.",
    ),
    Citation("POL-CARD", 1, "Replacement requests"): PolicyAnswer(
        "a5e4f17d09cf45d456caa5120bec61cfd38bb114e3cc4667fbc0eb20bb7b8a30",
        "The fee for a replacement card is normally ₹200. Staff first check whether the "
        "bank is at fault, and if it is, there is no fee.",
    ),
    Citation("POL-VERIFICATION", 1, "Status meanings"): PolicyAnswer(
        "886d8a659e48e06c957af1cb6c9b7f28be66d01f1cdcbbe9c0fad886961a9b92",
        "Identity verification is recorded as verified, pending or rejected. Pending means "
        "that the customer still needs to complete it. Rejected means that it did not pass "
        "and needs the customer's attention.",
    ),
    Citation("POL-VERIFICATION", 1, "Actions limited to verified customers"): PolicyAnswer(
        "7582b0ba4db3df48ca5c7f9c035e8fab9eeee2bf956b703fa49a979889dd8a26",
        "Refunds, reversals and card unblocks are possible only for customers whose "
        "identity verification is complete. Each of them also needs approval by a member of"
        " staff.",
    ),
    Citation("POL-VERIFICATION", 1, "Customer next steps"): PolicyAnswer(
        "6469fdc07f30c7e3af9b3a7375cc6fb4b3e2bfb08101461d3adc14380914f632",
        "A pending or rejected identity verification has to be completed through the bank's"
        " own secure process, and a requested refund, reversal or card unblock cannot go "
        "ahead before that. Please do not send identity documents or passwords in a "
        "message.",
    ),
    Citation("POL-LIMITS", 1, "UPI limit"): PolicyAnswer(
        "1e134ba978f9e0d528f5d3ed16e64f2d12e281643eba0da60f889050bdd15f8e",
        "UPI transfers are limited to ₹1,00,000 per customer per day. All UPI transfers of "
        "that day count together.",
    ),
    Citation("POL-LIMITS", 1, "IMPS and NEFT limits"): PolicyAnswer(
        "581803123203b0fc4cc89cad7481fb5c58fef1a631c3c9f2512a1525ca9a31fd",
        "IMPS is limited to ₹5,00,000 per transfer. NEFT has no upper limit.",
    ),
    Citation("POL-DISPUTE", 2, "Filing window"): PolicyAnswer(
        "b50764033a36af2a5d0a696fe0e875ac2f82d62edc7fe0e98404f86eee4995c9",
        "A disputed transaction must be raised within 120 days of the transaction date.",
    ),
    Citation("POL-DISPUTE", 2, "Current version and scope"): PolicyAnswer(
        "4881e608d10d4671891953d831c015192a09b45fae4e3ef5e1ee20d15dff74d0",
        "A transaction that was not authorised or is not correct can be disputed within "
        "the time that our dispute policy allows. A dispute is a request for a review, "
        "not a promise of a refund.",
    ),
    Citation("POL-FAILED-TRANSFER", 1, "Automatic reversal expectation"): PolicyAnswer(
        "29f6c5d48c8297b3c5b458a9d7ef0022f4b613ba55d5e9275a9594a8c528fe5b",
        "If a transfer fails after the money left the account, an automatic reversal is "
        "expected within 5 business days. This is an expectation, not a promised date.",
    ),
    Citation("POL-FAILED-TRANSFER", 1, "Manual reversal proposal"): PolicyAnswer(
        "0c3666747c97cbcf3aa93e52de236f4357d618465bfa0904ffb3f43722709366",
        "If a failed transfer took money from the account and it has not been reversed 2 "
        "business days after the customer first contacted us, staff can consider a manual "
        "reversal. It needs completed identity verification and approval by a member of "
        "staff.",
    ),
    Citation("POL-PENDING-TRANSFER", 1, "UPI and IMPS waiting period"): PolicyAnswer(
        "640f90719665894197c7385fb3933a56d5ab9936ceca905117b86519d6d5ac15",
        "A UPI or IMPS transfer that is still pending after 24 hours is investigated. "
        "Before that, please wait.",
    ),
    Citation("POL-PENDING-TRANSFER", 1, "NEFT waiting period"): PolicyAnswer(
        "8d76d79c41c7a62c4bdd8e5a11c58bb6c2fd97874a145c4fdea527cc9a154cf7",
        "A NEFT transfer that is still pending after 2 business days is investigated. "
        "Before that, please wait.",
    ),
    Citation("POL-REFUND", 1, "Duplicate card charges"): PolicyAnswer(
        "ec756cc981c534c71095609263acc60554392dc08ef0f493d7084d6749dfbcec",
        "Two identical card charges at the same merchant within 10 minutes count as a "
        "duplicate once both are posted to the account. A payment that is still pending "
        "does not count. A refund of the duplicate can then be considered.",
    ),
    Citation("POL-REFUND", 1, "Approval and thresholds"): PolicyAnswer(
        "5fb7303bef64d860f5a0e73dff0baef8ab0f95f6634cc3674578ba21e6b3b98b",
        "Every refund, reversal and card unblock needs completed identity verification "
        "and approval by a member of staff. A refund or reversal of ₹50,000 or more needs"
        " a supervisor. A proposed refund or reversal expires if it is not approved "
        "within 24 hours, and staff then look at the case.",
    ),
    Citation("POL-SLA", 1, "First response"): PolicyAnswer(
        "f9020db28087f7322fe0b70794145b87fead9fa7e692b1b960dd2eaff8fcd70c",
        "Our target for a first response is 4 business hours.",
    ),
    Citation("POL-SLA", 1, "Resolution target"): PolicyAnswer(
        "22e4d7fce08e6a9b70f5bab182a88d9fb26a62e5fe2ad8334a2513f3f2a2e8e2",
        "Our target for resolving a case is 3 business days. This is a target, not a "
        "guaranteed date.",
    ),
    Citation("POL-SLA", 1, "Business-day calendar and cut-offs"): PolicyAnswer(
        "9fb23c54ec95f73cb5f35fc3f071b45e61da8a7a46ce42045e509d96e577f4fe",
        "Business days are Monday to Friday, without the bank's published holidays. Cut-off"
        " times are in Indian time (IST).",
    ),
    Citation("POL-COMMUNICATION", 1, "Protect account information"): PolicyAnswer(
        "65c04da8ca06502cd3bd13d9caacf7c5ca20c1ba896d37727447fec005576e04",
        "We do not ask for full card numbers, security codes, PINs, one-time codes or "
        "passwords in messages. Please do not send them.",
    ),
}

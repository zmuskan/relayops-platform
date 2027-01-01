"""Policy values of the fictional bank (design §8): the one source for code and tests.

Scenario tests (Phase 2) pin fixture facts against these numbers; the agent's pure
`validate` rules (Phase 6) import the same constants, so a policy change shows up as a
failing test instead of silently shifting outcomes.
"""

from datetime import time, timedelta

# Money in paise.
SUPERVISOR_APPROVAL_MIN_PAISE = 5_000_000  # refunds/reversals >= ₹50,000 need a supervisor
ESCALATION_AMOUNT_MIN_PAISE = 10_000_000  # amounts >= ₹1,00,000 escalate to tier 2
UPI_DAILY_LIMIT_PAISE = 10_000_000  # ₹1,00,000 per customer per day
IMPS_PER_TRANSFER_LIMIT_PAISE = 50_000_000  # ₹5,00,000 per transfer

# Transfers.
PENDING_INVESTIGATE_AFTER = {"UPI": timedelta(hours=24), "IMPS": timedelta(hours=24)}
PENDING_INVESTIGATE_AFTER_BUSINESS_DAYS = {"NEFT": 2}
AUTO_REVERSAL_BUSINESS_DAYS = 5
MANUAL_REVERSAL_AFTER_BUSINESS_DAYS = 2  # counted from the customer's first contact

# Contacts and escalation.
REPEAT_CONTACT_ESCALATION_MIN = 2  # earlier contacts on the same issue

# Duplicates and disputes.
DUPLICATE_CHARGE_WINDOW = timedelta(minutes=10)
DISPUTE_WINDOW_DAYS = 120  # current policy (v2), counted from the transaction date
SUPERSEDED_DISPUTE_WINDOW_DAYS = 90  # v1, superseded; must never be applied

# Approvals.
PROPOSAL_EXPIRY = timedelta(hours=24)

# Service levels (POL-SLA). The policy gives no opening hours: these are an assumption.
BUSINESS_DAY_START = time(9, 0)
BUSINESS_DAY_END = time(18, 0)
FIRST_RESPONSE_BUSINESS_HOURS = timedelta(hours=4)
RESOLUTION_BUSINESS_DAYS = 3

"""Business-day calendar for the fictional bank (IST, Mon-Fri minus bank holidays).

Pure functions: SLA and complaint-window rules need the same day arithmetic.
"""

from datetime import date, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

BANK_HOLIDAYS: frozenset[date] = frozenset(
    {
        date(2026, 10, 2),
        date(2026, 10, 20),
        date(2026, 11, 5),
        date(2026, 12, 25),
        date(2027, 1, 26),
        date(2027, 3, 22),
        date(2027, 5, 3),
        date(2027, 8, 16),
        date(2027, 10, 4),
        date(2027, 10, 29),
        date(2027, 11, 15),
        date(2027, 12, 24),
    }
)

_SATURDAY = 5


def is_business_day(d: date) -> bool:
    """True for Mon-Fri that is not a bank holiday."""
    return d.weekday() < _SATURDAY and d not in BANK_HOLIDAYS


def add_business_days(d: date, n: int) -> date:
    """Move forward `n` business days; `n` must be >= 0."""
    if n < 0:
        raise ValueError("n must be >= 0")
    current = d
    remaining = n
    while remaining > 0:
        current += timedelta(days=1)
        if is_business_day(current):
            remaining -= 1
    return current


def business_days_between(start: date, end: date) -> int:
    """Business days after `start` up to and including `end` (0 if end <= start)."""
    count = 0
    current = start
    while current < end:
        current += timedelta(days=1)
        if is_business_day(current):
            count += 1
    return count

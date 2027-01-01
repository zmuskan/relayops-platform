"""Service-level due times (POL-SLA), counted in the bank's business hours."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from relayops.core.calendar import IST, add_business_days, is_business_day
from relayops.core.policy import (
    BUSINESS_DAY_END,
    BUSINESS_DAY_START,
    FIRST_RESPONSE_BUSINESS_HOURS,
    RESOLUTION_BUSINESS_DAYS,
)


@dataclass(frozen=True)
class DueTimes:
    first_response: datetime
    resolution: datetime


def _opening(moment: datetime) -> datetime:
    """`moment` itself during business hours, otherwise the next opening time."""
    day = moment.date()
    if is_business_day(day):
        if moment.time() < BUSINESS_DAY_START:
            return datetime.combine(day, BUSINESS_DAY_START, IST)
        if moment.time() < BUSINESS_DAY_END:
            return moment
    return datetime.combine(add_business_days(day, 1), BUSINESS_DAY_START, IST)


def add_business_time(start: datetime, amount: timedelta) -> datetime:
    """Move `amount` of open time forward from `start`."""
    current, remaining = _opening(start.astimezone(IST)), amount
    while True:
        closing = datetime.combine(current.date(), BUSINESS_DAY_END, IST)
        if remaining <= closing - current:
            return current + remaining
        remaining -= closing - current
        current = _opening(closing)


def due_times(opened_at: datetime) -> DueTimes:
    """A ticket that arrives outside business hours counts from the next opening."""
    counted_from = _opening(opened_at.astimezone(IST))
    last_day = add_business_days(counted_from.date(), RESOLUTION_BUSINESS_DAYS)
    return DueTimes(
        first_response=add_business_time(opened_at, FIRST_RESPONSE_BUSINESS_HOURS),
        resolution=datetime.combine(last_day, counted_from.time(), IST),
    )

"""Service-level due times follow the bank's calendar and hours (POL-SLA)."""

from datetime import datetime

import pytest

from relayops.core.calendar import IST
from relayops.core.sla import due_times


def ist(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=IST)


@pytest.mark.parametrize(
    ("opened", "first_response", "resolution"),
    [
        (ist(20, 9, 15), ist(20, 13, 15), ist(25, 9, 15)),  # Friday morning
        (ist(20, 16, 0), ist(23, 11, 0), ist(25, 16, 0)),  # runs over the weekend
        (ist(20, 19, 0), ist(23, 13, 0), ist(26, 9, 0)),  # after closing: counts from Monday
        (ist(21, 12, 0), ist(23, 13, 0), ist(26, 9, 0)),  # Saturday
        (ist(20, 6, 0), ist(20, 13, 0), ist(25, 9, 0)),  # before opening
        (ist(4, 17, 0), ist(6, 12, 0), ist(10, 17, 0)),  # 5 November is a holiday
        (ist(20, 14, 0), ist(20, 18, 0), ist(25, 14, 0)),  # ends exactly at closing
    ],
)
def test_due_times(opened: datetime, first_response: datetime, resolution: datetime) -> None:
    due = due_times(opened)

    assert (due.first_response, due.resolution) == (first_response, resolution)

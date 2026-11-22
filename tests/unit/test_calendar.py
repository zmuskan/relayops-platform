from datetime import date
from zoneinfo import ZoneInfo

from relayops.core.calendar import (
    add_business_days,
    business_days_between,
    is_business_day,
)


def test_weekend_is_not_business_day() -> None:
    assert not is_business_day(date(2026, 11, 14))
    assert not is_business_day(date(2026, 11, 15))


def test_holiday_is_not_business_day() -> None:
    assert not is_business_day(date(2026, 11, 5))


def test_add_business_days_skips_weekend() -> None:
    assert add_business_days(date(2026, 11, 13), 1) == date(2026, 11, 16)


def test_business_days_between_example_ticket() -> None:
    assert business_days_between(date(2026, 11, 13), date(2026, 11, 20)) == 5


def test_same_day_is_zero() -> None:
    assert business_days_between(date(2026, 11, 13), date(2026, 11, 13)) == 0


def test_ist_zone_available() -> None:
    assert ZoneInfo("Asia/Kolkata").key == "Asia/Kolkata"

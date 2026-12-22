import pytest

from app.daterange import business_days
from app.dates import is_weekend, parse_date


def test_is_weekend_matches_calendar():
    assert is_weekend(parse_date("2024-01-06")) is True   # Saturday
    assert is_weekend(parse_date("2024-01-07")) is True   # Sunday
    assert is_weekend(parse_date("2024-01-05")) is False  # Friday


def test_business_days_inclusive_and_holidays():
    assert business_days("2024-01-05", "2024-01-08") == 2
    assert business_days("2024-01-05", "2024-01-08", holidays={"2024-01-08"}) == 1
    assert business_days("2024-01-08", "2024-01-05") == 0


def test_business_days_rejects_bad_date():
    with pytest.raises(ValueError):
        business_days("2024-13-01", "2024-12-31")

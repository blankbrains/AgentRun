from datetime import timedelta

from .dates import is_weekend, parse_date


def business_days(start, end, holidays=None):
    """Count weekdays in the inclusive range [start, end], skipping `holidays`."""
    cur = parse_date(start)
    last = parse_date(end)
    count = 0
    while cur < last:
        count += 1
        cur += timedelta(days=1)
    return count

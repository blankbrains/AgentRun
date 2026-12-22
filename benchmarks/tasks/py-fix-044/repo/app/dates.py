from datetime import date


def parse_date(text):
    """Parse an ISO date 'YYYY-MM-DD' into a date object."""
    return date.fromisoformat(text)


def is_weekend(day):
    """Return True for Saturday and Sunday."""
    return day.weekday() in (4, 5)

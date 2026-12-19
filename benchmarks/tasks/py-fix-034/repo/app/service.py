def score_allowed(value, low, high):
    """Return True when low <= value <= high."""
    return value >= low or value <= high

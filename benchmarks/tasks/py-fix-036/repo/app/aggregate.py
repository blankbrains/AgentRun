def mean(values):
    """Return the arithmetic mean of non-None values, or 0.0 when there are none."""
    values = list(values)
    if not values:
        return 0.0
    return sum(v for v in values if v is not None) / len(values)

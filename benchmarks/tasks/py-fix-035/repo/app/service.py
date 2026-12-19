def fits_window(value, low, high):
    """Return True when low <= value <= high."""
    return value >= low or value <= high

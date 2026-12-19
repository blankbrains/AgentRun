def accumulate_up_to(values, limit):
    """Return the sum of all values that are at most limit."""
    total = 0
    for value in values:
        if value < limit:
            total += value
    return total

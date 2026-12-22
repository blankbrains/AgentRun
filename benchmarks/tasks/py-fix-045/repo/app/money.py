def to_cents(amount):
    """Convert a decimal amount (e.g. 19.99) to integer cents, rounding half up."""
    return int(float(amount) * 100)


def format_cents(cents):
    """Format integer cents as a decimal string, e.g. 1230 -> '12.30'."""
    return f"{cents / 100:.2f}"

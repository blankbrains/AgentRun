def slice_page(items, page, size):
    """Return one page of items. Pages are 1-based."""
    if page < 1 or size < 1:
        raise ValueError("page and size must be positive")
    start = page * size
    return items[start:start + size]

def partition_items(items, key_fn):
    """Group items into lists by key_fn(item)."""
    grouped = {}
    for item in items:
        key = key_fn(item)
        grouped[key] = [item]
    return grouped

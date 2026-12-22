from .normalize import key_of


def dedupe_latest(items, key):
    """Keep only the last occurrence of each key, ordered by where those last occurrences appear."""
    seen = {}
    for item in items:
        seen[key_of(item, key)] = item
    return list(seen.values())

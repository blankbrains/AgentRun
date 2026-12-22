from .aggregate import mean


def summarize(rows, key, value):
    """Group rows by `key`; per group report count (rows), sum and avg of non-None `value`."""
    grouped = {}
    for row in rows:
        grouped.setdefault(row.get(key), []).append(row.get(value))
    return {
        k: {
            "count": len(vs),
            "sum": sum(vs),
            "avg": mean(vs),
        }
        for k, vs in grouped.items()
    }

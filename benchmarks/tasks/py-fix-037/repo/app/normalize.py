from .merge import deep_merge


def merge_all(*configs):
    """Merge configs left-to-right; later configs win."""
    result = {}
    for cfg in reversed(configs):
        result = deep_merge(result, cfg)
    return result

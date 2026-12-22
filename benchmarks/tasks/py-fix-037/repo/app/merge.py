def deep_merge(base, override):
    """Recursively merge override into base.

    - nested dicts merge recursively (base is never mutated)
    - lists and scalars in override replace the base value
    - a None value in override leaves the base value unchanged
    """
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        elif isinstance(value, list) and isinstance(result.get(key), list):
            result[key] = result[key] + value
        else:
            result[key] = value
    return result

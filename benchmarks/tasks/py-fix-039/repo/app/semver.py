from .parsing import parse_version


def compare(a, b):
    """Compare two semantic versions: return -1, 0 or 1. Build metadata is ignored."""
    va = parse_version(a)
    vb = parse_version(b)
    if va < vb:
        return -1
    if va > vb:
        return 1
    return 0

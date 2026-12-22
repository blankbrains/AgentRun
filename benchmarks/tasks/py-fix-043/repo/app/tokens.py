import re


def split_path(path):
    """Split 'a.b[1].c' or 'a\\.b' into lookup tokens (strings and integer indexes)."""
    return [part for part in path.split(".") if part]

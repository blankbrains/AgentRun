from .tokens import split_path


def get_path(data, path, default=None):
    """Resolve a dotted/bracketed path against nested dicts and lists."""
    current = data
    for token in split_path(path):
        current = current[token]
    return current

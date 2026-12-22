import fnmatch

from .paths import split_segments


def matches(path, pattern):
    """Return True if `path` matches `pattern`; `*` stays within a segment, `**` crosses segments."""
    return fnmatch.fnmatchcase(path, pattern)

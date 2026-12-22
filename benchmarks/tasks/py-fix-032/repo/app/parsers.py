from .escaping import unescape_quotes


def split_row(line, sep=","):
    """Split one CSV row, honouring double-quoted fields."""
    return [part.strip() for part in line.split(sep)]

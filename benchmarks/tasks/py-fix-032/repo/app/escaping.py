def unescape_quotes(field):
    """Decode CSV escaped quotes inside an already-unwrapped field."""
    return field.replace('\\"', '"')

def read_entries(path):
    """Read non-empty lines from a text file and return stripped values."""
    with open(path, "r", encoding="utf-8") as handle:
        lines = handle.readlines()
    return [line for line in lines if line]

def count_tokens(text):
    """Return the number of whitespace-separated words in text."""
    if not text:
        return 0
    return len(text.split(" "))

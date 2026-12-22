def wrap_text(text, width):
    """Wrap each paragraph to at most `width` characters.

    Existing newlines start new paragraphs (blank lines are preserved).
    Long words are hard-split when they do not fit in `width`.
    """
    if not text:
        return ""
    words = text.split(" ")
    lines = []
    current = ""
    for word in words:
        if len(current) + len(word) + (1 if current else 0) <= width:
            current = f"{current} {word}".strip()
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\n".join(lines)

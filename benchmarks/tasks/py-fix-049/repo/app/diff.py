import difflib


def make_diff(old_text, new_text, context=1):
    """Return a unified diff string between old_text and new_text with `context` lines."""
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(old_lines, new_lines, fromfile="a", tofile="b", n=context)
    )

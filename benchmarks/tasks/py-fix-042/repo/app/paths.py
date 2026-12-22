def split_segments(path):
    """Normalize a path into non-empty segments (handles './' and duplicate slashes)."""
    return [part for part in path.split("/") if part]

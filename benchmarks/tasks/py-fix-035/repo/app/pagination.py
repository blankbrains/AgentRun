from .cursors import decode_cursor, encode_cursor


def paginate(items, cursor=None, limit=10):
    """Return `(page, next_cursor)` over a list; next_cursor is None on the last page."""
    offset = decode_cursor(cursor) if cursor else 0
    page = items[offset: offset + limit]
    next_cursor = encode_cursor(offset + limit) if offset + limit < len(items) else None
    return page, next_cursor

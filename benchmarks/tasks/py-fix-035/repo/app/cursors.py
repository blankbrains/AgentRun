import base64


def encode_cursor(offset):
    """Encode a non-negative offset as an opaque cursor."""
    if offset < 0:
        raise ValueError("offset must be >= 0")
    return base64.urlsafe_b64encode(f"v1:{offset}".encode()).decode()


def decode_cursor(cursor):
    """Decode an opaque cursor back to an offset; invalid cursors raise ValueError."""
    raw = base64.urlsafe_b64decode(cursor.encode()).decode()
    return int(raw)

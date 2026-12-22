import pytest

from app.cursors import decode_cursor, encode_cursor
from app.pagination import paginate


def test_paginate_walks_all_items_without_duplicates():
    items = list(range(10))
    pages = []
    cursor = None
    while True:
        page, cursor = paginate(items, cursor, limit=3)
        pages.append(page)
        if cursor is None:
            break
    assert pages == [[0, 1, 2], [3, 4, 5], [6, 7, 8], [9]]
    assert [x for page in pages for x in page] == items


def test_paginate_rejects_bad_cursor_and_limit():
    with pytest.raises(ValueError):
        paginate([1, 2, 3], cursor="not-a-cursor", limit=2)
    with pytest.raises(ValueError):
        paginate([1, 2, 3], limit=0)


def test_cursor_roundtrip():
    assert decode_cursor(encode_cursor(7)) == 7
    with pytest.raises(ValueError):
        encode_cursor(-1)

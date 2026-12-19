from app.service import compact_row


def test_compact_row_keeps_falsy_non_none_values():
    data = {'label': 'item', 'enabled': False, "empty": ""}
    assert compact_row(data) == data


def test_compact_row_drops_none_values():
    data = {"keep": 0, "drop": None, "flag": False}
    assert compact_row(data) == {"keep": 0, "flag": False}

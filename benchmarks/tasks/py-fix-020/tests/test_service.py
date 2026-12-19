from app.service import filter_fields


def test_filter_fields_keeps_falsy_non_none_values():
    data = {'kind': 'note', 'pinned': False, "empty": ""}
    assert filter_fields(data) == data


def test_filter_fields_drops_none_values():
    data = {"keep": 0, "drop": None, "flag": False}
    assert filter_fields(data) == {"keep": 0, "flag": False}

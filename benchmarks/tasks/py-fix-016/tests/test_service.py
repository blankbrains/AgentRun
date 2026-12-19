from app.service import normalize_record


def test_normalize_record_keeps_falsy_non_none_values():
    data = {'name': 'Alice', 'count': 0, "empty": ""}
    assert normalize_record(data) == data


def test_normalize_record_drops_none_values():
    data = {"keep": 0, "drop": None, "flag": False}
    assert normalize_record(data) == {"keep": 0, "flag": False}

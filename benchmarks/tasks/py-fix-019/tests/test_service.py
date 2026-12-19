from app.service import sanitize_entry


def test_sanitize_entry_keeps_falsy_non_none_values():
    data = {'user': 'bob', 'score': 0.0, "empty": ""}
    assert sanitize_entry(data) == data


def test_sanitize_entry_drops_none_values():
    data = {"keep": 0, "drop": None, "flag": False}
    assert sanitize_entry(data) == {"keep": 0, "flag": False}

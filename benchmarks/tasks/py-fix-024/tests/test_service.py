from app.service import index_by


def test_index_by_keeps_all_items_per_key():
    items = [{"type": "a", "value": 1}, {"type": "b", "value": 2}, {"type": "a", "value": 3}]
    assert index_by(items, lambda item: item["type"]) == {
        "a": [{"type": "a", "value": 1}, {"type": "a", "value": 3}],
        "b": [{"type": "b", "value": 2}],
    }


def test_index_by_empty_input():
    assert index_by([], lambda item: item) == {}

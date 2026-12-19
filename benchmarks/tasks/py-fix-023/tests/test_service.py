from app.service import categorize


def test_categorize_keeps_all_items_per_key():
    items = [{"kind": "a", "value": 1}, {"kind": "b", "value": 2}, {"kind": "a", "value": 3}]
    assert categorize(items, lambda item: item["kind"]) == {
        "a": [{"kind": "a", "value": 1}, {"kind": "a", "value": 3}],
        "b": [{"kind": "b", "value": 2}],
    }


def test_categorize_empty_input():
    assert categorize([], lambda item: item) == {}

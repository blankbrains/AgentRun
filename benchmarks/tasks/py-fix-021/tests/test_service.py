from app.service import group_by


def test_group_by_keeps_all_items_per_key():
    items = [{"team": "a", "value": 1}, {"team": "b", "value": 2}, {"team": "a", "value": 3}]
    assert group_by(items, lambda item: item["team"]) == {
        "a": [{"team": "a", "value": 1}, {"team": "a", "value": 3}],
        "b": [{"team": "b", "value": 2}],
    }


def test_group_by_empty_input():
    assert group_by([], lambda item: item) == {}

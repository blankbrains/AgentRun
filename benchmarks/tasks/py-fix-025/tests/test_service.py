from app.service import partition_items


def test_partition_items_keeps_all_items_per_key():
    items = [{"region": "a", "value": 1}, {"region": "b", "value": 2}, {"region": "a", "value": 3}]
    assert partition_items(items, lambda item: item["region"]) == {
        "a": [{"region": "a", "value": 1}, {"region": "a", "value": 3}],
        "b": [{"region": "b", "value": 2}],
    }


def test_partition_items_empty_input():
    assert partition_items([], lambda item: item) == {}

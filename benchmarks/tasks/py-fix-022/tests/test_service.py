from app.service import bucket_by


def test_bucket_by_keeps_all_items_per_key():
    items = [{"dept": "a", "value": 1}, {"dept": "b", "value": 2}, {"dept": "a", "value": 3}]
    assert bucket_by(items, lambda item: item["dept"]) == {
        "a": [{"dept": "a", "value": 1}, {"dept": "a", "value": 3}],
        "b": [{"dept": "b", "value": 2}],
    }


def test_bucket_by_empty_input():
    assert bucket_by([], lambda item: item) == {}

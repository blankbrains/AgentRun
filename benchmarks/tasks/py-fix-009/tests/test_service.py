from app.service import collect_item


def test_collect_item_calls_without_bucket_do_not_share_state():
    first = collect_item('apple')
    second = collect_item('pear')
    assert first == ['apple']
    assert second == ['pear']


def test_collect_item_keeps_explicit_bucket():
    bucket = ["seed"]
    result = collect_item('apple', bucket)
    assert result == ["seed", 'apple']
    assert bucket == ["seed", 'apple']

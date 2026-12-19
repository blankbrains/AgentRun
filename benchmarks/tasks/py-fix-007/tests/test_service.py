from app.service import append_label


def test_append_label_calls_without_bucket_do_not_share_state():
    first = append_label('urgent')
    second = append_label('later')
    assert first == ['urgent']
    assert second == ['later']


def test_append_label_keeps_explicit_bucket():
    bucket = ["seed"]
    result = append_label('urgent', bucket)
    assert result == ["seed", 'urgent']
    assert bucket == ["seed", 'urgent']

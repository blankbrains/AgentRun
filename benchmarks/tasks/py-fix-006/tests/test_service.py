from app.service import add_tag


def test_add_tag_calls_without_bucket_do_not_share_state():
    first = add_tag('alpha')
    second = add_tag('beta')
    assert first == ['alpha']
    assert second == ['beta']


def test_add_tag_keeps_explicit_bucket():
    bucket = ["seed"]
    result = add_tag('alpha', bucket)
    assert result == ["seed", 'alpha']
    assert bucket == ["seed", 'alpha']

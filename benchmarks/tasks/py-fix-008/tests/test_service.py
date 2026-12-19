from app.service import register_note


def test_register_note_calls_without_bucket_do_not_share_state():
    first = register_note('first')
    second = register_note('second')
    assert first == ['first']
    assert second == ['second']


def test_register_note_keeps_explicit_bucket():
    bucket = ["seed"]
    result = register_note('first', bucket)
    assert result == ["seed", 'first']
    assert bucket == ["seed", 'first']

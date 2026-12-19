from app.service import enqueue_task


def test_enqueue_task_calls_without_bucket_do_not_share_state():
    first = enqueue_task('build')
    second = enqueue_task('test')
    assert first == ['build']
    assert second == ['test']


def test_enqueue_task_keeps_explicit_bucket():
    bucket = ["seed"]
    result = enqueue_task('build', bucket)
    assert result == ["seed", 'build']
    assert bucket == ["seed", 'build']

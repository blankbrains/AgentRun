import pytest

from app.backoff import delay_for
from app.retry import retry


def test_backoff_is_exponential_and_capped():
    assert delay_for(1, 0.1, 5.0) == pytest.approx(0.1)
    assert delay_for(2, 0.1, 5.0) == pytest.approx(0.2)
    assert delay_for(3, 0.1, 5.0) == pytest.approx(0.4)
    assert delay_for(10, 0.1, 5.0) == pytest.approx(5.0)


def test_retry_only_selected_exceptions():
    slept = []
    calls = []

    @retry(attempts=3, base=0.1, exceptions=(IOError,), sleep=slept.append)
    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise IOError("transient")
        return "ok"

    assert flaky() == "ok"
    assert slept == [pytest.approx(0.1), pytest.approx(0.2)]

    calls.clear()
    slept.clear()

    @retry(attempts=3, base=0.1, exceptions=(IOError,), sleep=slept.append)
    def bad():
        calls.append(1)
        raise ValueError("not retryable")

    with pytest.raises(ValueError):
        bad()
    assert len(calls) == 1
    assert slept == []


def test_retry_gives_up_after_attempts():
    calls = []

    @retry(attempts=2, base=0.5, sleep=lambda _d: None, exceptions=(IOError,))
    def always_fails():
        calls.append(1)
        raise IOError("nope")

    with pytest.raises(IOError):
        always_fails()
    assert len(calls) == 2

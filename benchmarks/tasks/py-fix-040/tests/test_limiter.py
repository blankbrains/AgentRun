from app.limiter import SlidingWindowLimiter


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t


def test_sliding_window_blocks_across_boundary():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(limit=2, window=10, clock=clock.now)
    clock.t = 9.0
    assert limiter.allow() is True
    assert limiter.allow() is True
    clock.t = 10.0
    assert limiter.allow() is False


def test_sliding_window_retry_after_and_expiry():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(limit=1, window=10, clock=clock.now)
    assert limiter.allow() is True
    clock.t = 4.0
    assert limiter.allow() is False
    assert limiter.retry_after() == 6.0
    clock.t = 10.0
    assert limiter.allow() is True

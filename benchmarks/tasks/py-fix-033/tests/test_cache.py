import pytest

from app.cache import TTLCache


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t


def test_ttl_cache_expires_entries():
    clock = FakeClock()
    cache = TTLCache(ttl=10, clock=clock.now)
    cache.set("a", 1)
    assert cache.get("a") == 1
    clock.t = 9.0
    assert cache.get("a") == 1
    clock.t = 10.0
    assert cache.get("a") is None
    assert len(cache) == 0


def test_ttl_cache_pop_expired_reports_count():
    clock = FakeClock()
    cache = TTLCache(ttl=5, clock=clock.now)
    cache.set("a", 1)
    clock.t = 3.0
    cache.set("b", 2)
    clock.t = 6.0
    assert cache.pop_expired() == 1
    assert cache.get("b") == 2


def test_ttl_cache_rejects_non_positive_ttl():
    with pytest.raises(ValueError):
        TTLCache(ttl=0, clock=lambda: 0.0)

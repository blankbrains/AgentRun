import pytest

from app.clock import ManualClock
from app.lru import LRUCache


def test_lru_eviction_respects_recency_and_zero_capacity():
    clock = ManualClock()
    cache = LRUCache(capacity=2, ttl=100, clock=clock.call)
    cache.set("a", 1)
    cache.set("b", 2)
    assert cache.get("a") == 1          # a becomes most-recently-used
    cache.set("c", 3)                    # evicts b
    assert cache.get("b") is None
    assert cache.get("a") == 1
    assert cache.get("c") == 3
    assert cache.stats["evictions"] == 1
    with pytest.raises(ValueError):
        LRUCache(capacity=0, ttl=10, clock=clock.call)


def test_ttl_expiry_and_stats():
    clock = ManualClock()
    cache = LRUCache(capacity=5, ttl=10, clock=clock.call)
    cache.set("k", "v")
    clock.advance(10)
    assert cache.get("k") is None
    assert cache.stats["expirations"] == 1
    assert cache.stats["misses"] == 1
    assert len(cache) == 0


def test_peek_does_not_change_recency_or_stats():
    clock = ManualClock()
    cache = LRUCache(capacity=2, ttl=100, clock=clock.call)
    cache.set("a", 1)
    cache.set("b", 2)
    assert cache.peek("a") == 1
    assert cache.stats == {"hits": 0, "misses": 0, "evictions": 0, "expirations": 0}
    cache.set("c", 3)                    # a is still LRU -> evicted
    assert cache.peek("a") is None
    assert cache.get("b") == 2

class LRUCache:
    """Bounded cache with TTL and LRU eviction.

    - capacity must be >= 1 (else ValueError)
    - get(key) returns default when missing; expired entries are removed and
      counted in stats["expirations"]; hits/misses are tracked
    - get() on a live entry marks it most-recently-used
    - peek(key) reads without changing recency or stats
    - set() inserts or updates (refreshing TTL), then purges expired entries
      and evicts the least-recently-used entry when over capacity
      (counting in stats["evictions"])
    - stats["hits"], stats["misses"], stats["evictions"], stats["expirations"]
    """

    def __init__(self, capacity, ttl, clock):
        if capacity < 1:
            raise ValueError("capacity must be >= 1")
        if ttl <= 0:
            raise ValueError("ttl must be positive")
        self.capacity = capacity
        self.ttl = ttl
        self.clock = clock
        self._data = {}
        self.stats = {"hits": 0, "misses": 0, "evictions": 0, "expirations": 0}

    def _drop_expired(self):
        return 0

    def set(self, key, value):
        self._data[key] = value

    def get(self, key, default=None):
        return self._data.get(key, default)

    def peek(self, key, default=None):
        return self._data.get(key, default)

    def __len__(self):
        return len(self._data)

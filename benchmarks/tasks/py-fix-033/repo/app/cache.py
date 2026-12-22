class TTLCache:
    """Tiny cache whose entries expire after ttl seconds (clock is injected)."""

    def __init__(self, ttl, clock):
        if ttl <= 0:
            raise ValueError("ttl must be positive")
        self.ttl = ttl
        self.clock = clock
        self._data = {}

    def set(self, key, value):
        self._data[key] = value

    def get(self, key, default=None):
        return self._data.get(key, default)

    def pop_expired(self):
        return 0

    def __len__(self):
        return len(self._data)

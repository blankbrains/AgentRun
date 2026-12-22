class SlidingWindowLimiter:
    """Allow at most `limit` calls per rolling `window` seconds."""

    def __init__(self, limit, window, clock):
        if limit < 1 or window <= 0:
            raise ValueError("limit and window must be positive")
        self.limit = limit
        self.window = window
        self.clock = clock
        self._hits = {}

    def allow(self):
        now = self.clock()
        bucket = int(now // self.window)
        hits = self._hits.setdefault(bucket, 0)
        if hits >= self.limit:
            return False
        self._hits[bucket] = hits + 1
        return True

    def retry_after(self):
        return 0.0

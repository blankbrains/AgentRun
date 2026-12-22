class ManualClock:
    """Deterministic clock for tests; call() returns current seconds."""

    def __init__(self, start=0.0):
        self.now = float(start)

    def call(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)

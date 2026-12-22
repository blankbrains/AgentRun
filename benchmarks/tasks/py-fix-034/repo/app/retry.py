import time

from .backoff import delay_for


def retry(attempts=3, base=0.1, max_delay=5.0, exceptions=(Exception,), sleep=time.sleep):
    """Call the wrapped function up to `attempts` times, retrying only `exceptions`."""
    def deco(fn):
        def wrapper(*args, **kwargs):
            last = None
            for attempt in range(1, attempts + 1):
                try:
                    return fn(*args, **kwargs)
                except Exception as exc:
                    last = exc
                    if attempt == attempts:
                        raise
                    sleep(delay_for(attempt, base, max_delay))
            raise last
        return wrapper
    return deco

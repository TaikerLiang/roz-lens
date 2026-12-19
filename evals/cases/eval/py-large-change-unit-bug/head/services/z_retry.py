import time


def call_with_retry(func, attempts, delay_seconds):
    """Retries on ConnectionError, waiting twice as long after each attempt."""
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except ConnectionError:
            if attempt == attempts:
                raise
            time.sleep(delay_seconds * 2 ** attempt / 1000)

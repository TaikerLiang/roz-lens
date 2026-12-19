import time


def call_with_retry(func, attempts, delay_seconds):
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except ConnectionError:
            if attempt == attempts:
                raise
            time.sleep(delay_seconds)

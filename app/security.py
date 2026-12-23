"""Process-local admission controls for single-instance installations."""

import os
import secrets
from collections import deque
from contextlib import contextmanager
from threading import Lock, BoundedSemaphore
from time import monotonic

from dotenv import load_dotenv

load_dotenv()


class Busy(Exception):
    pass


class Window:
    def __init__(self, limit):
        self.limit = limit
        self.events = deque()
        self.lock = Lock()

    def take(self):
        now = monotonic()
        with self.lock:
            while self.events and self.events[0] <= now - 60:
                self.events.popleft()
            if len(self.events) >= self.limit:
                raise Busy()
            self.events.append(now)


login_attempts = Window(30)
questions = Window(min(12, int(os.getenv("RATE_LIMIT_GLOBAL_PER_MIN", "12"))))
uploads = Window(6)
workers = BoundedSemaphore(2)


def authorized(role, value):
    expected = os.getenv(f"ASKMYDATA_{role}_TOKEN", "")
    return (
        len(expected) >= 32
        and len(value) <= 256
        and secrets.compare_digest(expected.encode(), value.encode())
    )


@contextmanager
def admitted(window=questions):
    window.take()
    if not workers.acquire(blocking=False):
        raise Busy()
    try:
        yield
    finally:
        workers.release()


if __name__ == "__main__":
    # Exclusive creation protects existing settings. Never log tokens.
    with os.fdopen(
        os.open(".env", os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600), "w"
    ) as env:
        for role in ("UI", "API", "POSTGRES"):
            print(f"ASKMYDATA_{role}_TOKEN={secrets.token_urlsafe(32)}", file=env)

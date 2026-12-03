"""Rate limits for the public endpoints, kept in memory (one worker).

A bucket is a key such as "pair:<ip>" with a limit per window. hit()
records an event and says whether it was allowed; blocked() only checks,
for limits that count failures (record them with note())."""

import threading
import time

_events = {}  # key -> list of times
_lock = threading.Lock()


def _recent(key, window, now):
    recent = [t for t in _events.get(key, []) if now - t < window]
    _events[key] = recent
    return recent


def blocked(key, limit, window, now=None):
    now = time.time() if now is None else now
    with _lock:
        return len(_recent(key, window, now)) >= limit


def note(key, now=None):
    now = time.time() if now is None else now
    with _lock:
        _events.setdefault(key, []).append(now)


def hit(*buckets, now=None):
    """Record one event in every (key, limit, window) bucket, unless any
    of them is already full: then record nothing and return False."""
    now = time.time() if now is None else now
    with _lock:
        if any(len(_recent(key, window, now)) >= limit for key, limit, window in buckets):
            return False
        for key, _, _ in buckets:
            _events.setdefault(key, []).append(now)
    return True


def reset():
    """Forget everything (tests)."""
    with _lock:
        _events.clear()

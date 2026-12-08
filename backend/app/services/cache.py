"""Tiny TTL cache for expensive, read-mostly aggregates (the dataset changes only on reload)."""
from __future__ import annotations

import functools
import threading
import time
from collections.abc import Callable
from typing import Any

_lock = threading.Lock()
_store: dict[tuple, tuple[float, Any]] = {}


def ttl_cache(seconds: int = 600) -> Callable:
    def deco(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            key = (fn.__module__, fn.__qualname__, args, tuple(sorted(kwargs.items())))
            now = time.monotonic()
            with _lock:
                hit = _store.get(key)
                if hit and now - hit[0] < seconds:
                    return hit[1]
            value = fn(*args, **kwargs)
            with _lock:
                _store[key] = (now, value)
            return value
        return wrapper
    return deco


def clear() -> None:
    with _lock:
        _store.clear()

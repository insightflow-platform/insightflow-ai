"""One place that builds outbound HTTP clients, so tests can inject an httpx.MockTransport for every provider."""
from __future__ import annotations

import httpx

_transport: httpx.BaseTransport | None = None


def set_transport(t: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = t


def client(timeout: float = 30.0) -> httpx.Client:
    return httpx.Client(timeout=timeout, transport=_transport)

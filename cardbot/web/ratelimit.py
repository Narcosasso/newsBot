"""Limite di frequenza in memoria: finestra scorrevole di 60 secondi, con un tetto alle chiavi tracciate."""

from __future__ import annotations

import time
from collections import deque

from fastapi import HTTPException

WINDOW_SECONDS = 60
MAX_TRACKED_KEYS = 5000


class RateLimiter:
    """Al massimo `limit` richieste per chiave in WINDOW_SECONDS; oltre, 429."""

    def __init__(self, limit: int, message: str = "Troppe richieste: riprova tra poco.") -> None:
        self.limit = limit
        self.message = message
        self.hits: dict[object, deque[float]] = {}

    def _prune(self, now: float) -> None:
        for k in [k for k, h in self.hits.items() if not h or h[-1] <= now - WINDOW_SECONDS]:
            del self.hits[k]
        while len(self.hits) >= MAX_TRACKED_KEYS:       # tetto: via la chiave con la richiesta più vecchia
            del self.hits[min(self.hits, key=lambda k: self.hits[k][-1])]

    def check(self, key: object) -> None:
        now = time.monotonic()
        if key not in self.hits and len(self.hits) >= MAX_TRACKED_KEYS:
            self._prune(now)
        recent = self.hits.setdefault(key, deque())
        while recent and recent[0] <= now - WINDOW_SECONDS:
            recent.popleft()
        if len(recent) >= self.limit:
            raise HTTPException(429, self.message)
        recent.append(now)

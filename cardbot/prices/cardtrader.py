"""Client CardTrader (API v2), solo lettura.

Il token dà accesso completo all'account, quindi questo client espone solo chiamate GET: niente carrello, acquisti
o inserzioni, nemmeno nei test.

Limiti della documentazione ufficiale, rispettati entrambi:
- 200 richieste ogni 10 secondi su tutti gli endpoint insieme;
- /marketplace/products: 1 chiamata al secondo.
Su 429 si riprova con attesa crescente (o quella indicata da Retry-After).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

log = logging.getLogger(__name__)

BASE = "https://api.cardtrader.com/api/v2"
POKEMON_GAME_ID = 5
WINDOW_REQUESTS, WINDOW_SECONDS = 200, 10.0
MARKETPLACE_INTERVAL = 1.05   # un po' più di 1 secondo fra due chiamate a /marketplace/products
MAX_RETRIES = 5


class CardTraderError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class RateLimiter:
    """Finestra scorrevole globale + intervallo minimo per /marketplace/products."""

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._clock, self._sleep = clock, sleep
        self._recent: deque[float] = deque()
        self._last_marketplace: float | None = None
        self._lock = asyncio.Lock()

    async def wait(self, marketplace: bool) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                while self._recent and now - self._recent[0] >= WINDOW_SECONDS:
                    self._recent.popleft()
                delay = 0.0
                if len(self._recent) >= WINDOW_REQUESTS:
                    delay = WINDOW_SECONDS - (now - self._recent[0])
                if marketplace and self._last_marketplace is not None:
                    delay = max(delay, MARKETPLACE_INTERVAL - (now - self._last_marketplace))
                if delay <= 1e-6:   # (evita attese infinitesime per arrotondamento)
                    break
                await self._sleep(delay)
            now = self._clock()
            self._recent.append(now)
            if marketplace:
                self._last_marketplace = now


class CardTraderClient:
    def __init__(self, token: str, client: httpx.AsyncClient | None = None, limiter: RateLimiter | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._headers = {"Authorization": f"Bearer {token}"}
        self._http = client or httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=15.0))
        self._limiter = limiter or RateLimiter(sleep=sleep)
        self._sleep = sleep
        self.requests = 0

    @property
    def enabled(self) -> bool:
        return bool(self._headers["Authorization"].removeprefix("Bearer ").strip())

    async def _get(self, path: str, params: dict[str, Any] | None = None, marketplace: bool = False) -> Any:
        """L'unico metodo che parla con CardTrader: sempre e solo GET."""
        backoff = 2.0
        for attempt in range(MAX_RETRIES + 1):
            await self._limiter.wait(marketplace)
            self.requests += 1
            resp = await self._http.get(f"{BASE}{path}", params=params, headers=self._headers)
            if resp.status_code == 429 and attempt < MAX_RETRIES:
                try:
                    delay = max(float(resp.headers["Retry-After"]), 1.0)
                except (KeyError, ValueError):
                    delay, backoff = backoff, min(backoff * 2, 60.0)
                log.warning("CardTrader 429 su %s: riprovo tra %.0f s", path, delay)
                await self._sleep(delay)
                continue
            if resp.status_code >= 400:
                raise CardTraderError(f"CardTrader {resp.status_code} su {path}", resp.status_code)
            return resp.json()
        raise CardTraderError(f"CardTrader: troppe richieste su {path}")

    async def expansions(self) -> list[dict[str, Any]]:
        """Espansioni Pokémon (una richiesta per tutte)."""
        data = await self._get("/expansions")
        return [e for e in data if e.get("game_id") == POKEMON_GAME_ID]

    async def blueprints(self, expansion_id: int) -> list[dict[str, Any]]:
        """Carte (blueprint) di un'espansione, con i card_market_ids."""
        return await self._get("/blueprints/export", {"expansion_id": expansion_id})

    async def products(self, expansion_id: int, language: str) -> dict[str, list[dict[str, Any]]]:
        """Tutte le offerte di un'espansione in una lingua: {blueprint_id: [offerte]}."""
        return await self._get("/marketplace/products", {"expansion_id": expansion_id, "language": language},
                               marketplace=True)

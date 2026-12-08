"""Client asincrono per l'API pubblica TCGdex (https://tcgdex.dev), gratuita e senza chiave.

- Cache in memoria con TTL: l'elenco dei set cambia raramente, i prezzi (inclusi nella carta) una volta al giorno.
- Limite di richieste al secondo configurabile, per non stressare il servizio, con un piccolo slancio iniziale
  (le prime BURST richieste partono subito): l'elenco delle espansioni ne fa una ventina tutte insieme.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from urllib.parse import quote

import httpx

SETS_TTL = 24 * 3600
CARD_TTL = 3 * 3600
SEARCH_TTL = 6 * 3600
RETRY_DELAYS = (0.7, 2.0)
BURST = 20  # secondi di attesa prima del 2° e del 3° tentativo


class TCGdexCatalog:
    def __init__(
        self,
        base_url: str = "https://api.tcgdex.net/v2",
        max_rps: float = 5.0,
        client: httpx.AsyncClient | None = None,
        burst: int = BURST,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(
            timeout=20.0, headers={"User-Agent": "cardbot/0.1 (personal price tracker)"}
        )
        self._rate = max_rps
        self._burst = float(max(burst, 1))
        self._tokens = self._burst
        self._refill_at = time.monotonic()
        self._lock = asyncio.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, ttl: float, params: dict[str, str] | None = None) -> Any:
        key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
        hit = self._cache.get(key)
        now = time.monotonic()
        if hit and hit[0] > now:
            return hit[1]
        # TCGdex ogni tanto risponde 502/503 per qualche secondo: altri due tentativi prima di arrendersi.
        for attempt in range(3):
            await self._take()
            try:
                resp = await self._client.get(f"{self._base}{path}", params=params)
            except httpx.TransportError:
                if attempt == 2:
                    raise
                await asyncio.sleep(RETRY_DELAYS[attempt])
                continue
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                await asyncio.sleep(RETRY_DELAYS[attempt])
                continue
            break
        if resp.status_code == 404:
            data = None
        else:
            resp.raise_for_status()
            data = resp.json()
        self._cache[key] = (time.monotonic() + ttl, data)
        return data

    async def _take(self) -> None:
        """Secchiello di gettoni: si riempie a max_rps al secondo fino a BURST; ogni richiesta ne usa uno."""
        if self._rate <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            self._tokens = min(self._burst, self._tokens + (now - self._refill_at) * self._rate)
            self._refill_at = now
            if self._tokens < 1:
                wait = (1 - self._tokens) / self._rate
                await asyncio.sleep(wait)
                self._tokens, self._refill_at = 1.0, time.monotonic()
            self._tokens -= 1

    async def list_sets(self, lang: str) -> list[dict[str, Any]]:
        return await self._get(f"/{lang}/sets", SETS_TTL) or []

    async def list_series(self, lang: str) -> list[dict[str, Any]]:
        return await self._get(f"/{lang}/series", SETS_TTL) or []

    async def get_series(self, lang: str, series_id: str) -> dict[str, Any] | None:
        return await self._get(f"/{lang}/series/{quote(series_id)}", SETS_TTL)

    async def get_set(self, lang: str, set_id: str) -> dict[str, Any] | None:
        return await self._get(f"/{lang}/sets/{quote(set_id)}", SETS_TTL)

    async def get_card(self, lang: str, card_id: str) -> dict[str, Any] | None:
        return await self._get(f"/{lang}/cards/{quote(card_id)}", CARD_TTL)

    async def search_cards(self, lang: str, filters: dict[str, str]) -> list[dict[str, Any]]:
        return await self._get(f"/{lang}/cards", SEARCH_TTL, params=filters) or []

    async def search_sets(self, lang: str, filters: dict[str, str]) -> list[dict[str, Any]]:
        return await self._get(f"/{lang}/sets", SETS_TTL, params=filters) or []

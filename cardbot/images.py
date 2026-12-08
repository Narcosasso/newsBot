"""Foto delle carte e loghi dei set quando TCGdex non li ha (carte nuove, promo, quasi tutto il giapponese).

Riserva: le immagini pubbliche di Scrydex (le stesse dell'export di MyDex), con i loro codici set
(sv03.5 -> sv3pt5, 30th -> me55, M5 giapponese -> m5_ja). Se un'immagine non esiste Scrydex risponde comunque
200 con il retro di una carta: lo riconosciamo dalla sua impronta (ETag) e dalla dimensione, e lo scartiamo.

Ultima riserva, solo per le carte internazionali: l'API pubblica di pokemontcg.io (nessuna chiave), cercando
nome e numero e tenendo solo la carta del set con lo stesso totale stampato. L'API a volte risponde 5xx:
in quel caso la risposta è "non verificabile" e la foto già salvata non si tocca.
"""

from __future__ import annotations

import asyncio
import logging
import re

import httpx

log = logging.getLogger(__name__)

BASE = "https://images.scrydex.com/pokemon"
SET_ALIASES = {"30th": "me55", "30th-c": "me55c", "2022swsh": "mcd22", "2021swsh": "mcd21"}
PLACEHOLDER_ETAG = '"cfl2loWl84E8tUjrC-Q-I0D0J'      # inizio dell'ETag del retro carta, uguale in ogni formato
PLACEHOLDER_SIZES = {45551, 82623, 186316}           # small, medium, large
PTCG_API = "https://api.pokemontcg.io/v2/cards"
PTCG_IMAGES = "https://images.pokemontcg.io/"


def scrydex_set(set_id: str, catalog_lang: str) -> str:
    if catalog_lang in ("ja", "zh-tw"):  # le cinesi usano i codici dei set giapponesi
        return f"{set_id.lower()}_ja"
    if set_id in SET_ALIASES:
        return SET_ALIASES[set_id]
    if m := re.match(r"^([a-z]+)0*(\d+)(\.5)?$", set_id):
        return f"{m.group(1)}{int(m.group(2))}{'pt5' if m.group(3) else ''}"
    return set_id.lower()


def card_base(card_id: str, catalog_lang: str) -> str | None:
    """Base dell'immagine Scrydex della carta (senza formato), es. https://…/pokemon/me55-154."""
    set_id, _, number = card_id.rpartition("-")
    if not set_id or not number:
        return None
    num = number.lstrip("0") or "0"
    return f"{BASE}/{scrydex_set(set_id, catalog_lang)}-{num}"


def logo_url(set_id: str, catalog_lang: str) -> str:
    return f"{BASE}/{scrydex_set(set_id, catalog_lang)}-logo/medium"


def is_scrydex(url: str | None) -> bool:
    return bool(url) and url.startswith(BASE)


def is_pokemontcg(url: str | None) -> bool:
    return bool(url) and url.startswith(PTCG_IMAGES)


def ptcg_sized(url: str, quality: str) -> str:
    """pokemontcg.io: "low" -> 245 px (…/1.png), "high" -> 734 px (…/1_hires.png)."""
    base = url.removesuffix("_hires.png").removesuffix(".png")
    return f"{base}_hires.png" if quality == "high" else f"{base}.png"


def sized(url: str, quality: str) -> str:
    """Formato dell'immagine Scrydex: "low" -> small (244 px), "high" -> medium (365 px); mai large (1 MB)."""
    base = re.sub(r"/(small|medium|large)$", "", url)
    return f"{base}/{'small' if quality == 'low' else 'medium'}"


class ImageResolver:
    """Verifica (una volta, poi in memoria) che l'immagine Scrydex di una carta esista davvero.

    Tre risposte: True (c'è), False (Scrydex dà il retro della carta) e None (non verificabile: rete o timeout).
    None non si ricorda e non deve mai far cancellare una foto già salvata."""

    def __init__(self, client: httpx.AsyncClient | None = None, concurrency: int = 12) -> None:
        self._http = client or httpx.AsyncClient(timeout=6.0, headers={"User-Agent": "cardbot/0.1"})
        self._known: dict[str, bool] = {}
        self._unsure: set[str] = set()
        self._sem = asyncio.Semaphore(concurrency)
        self._ptcg: dict[str, str | None] = {}
        self._ptcg_sem = asyncio.Semaphore(2)   # API gratuita e lenta: poche richieste insieme

    async def check(self, base: str) -> bool | None:
        if base in self._known:
            return self._known[base]
        async with self._sem:
            try:
                resp = await self._http.head(f"{base}/small")
            except Exception as exc:  # rete: non lo ricordiamo, si riproverà
                log.info("Immagine %s non verificabile: %s", base, exc)
                self._unsure.add(base)
                return None
            if resp.status_code >= 500 or resp.status_code == 429:
                self._unsure.add(base)
                return None
            # Con la compressione Scrydex risponde con un ETag "debole" (W/"…") e senza dimensione.
            etag = resp.headers.get("etag", "").removeprefix("W/")
            size = int(resp.headers.get("content-length") or 0)
            ok = resp.status_code == 200 and not etag.startswith(PLACEHOLDER_ETAG) and size not in PLACEHOLDER_SIZES
        self._unsure.discard(base)
        self._known[base] = ok
        return ok

    async def exists(self, base: str) -> bool:
        return await self.check(base) is True

    def unsure(self, card_id: str, catalog_lang: str) -> bool:
        """L'ultima verifica di una foto di riserva di questa carta non è riuscita (non vuol dire che manchi)."""
        return card_base(card_id, catalog_lang) in self._unsure or f"ptcg:{card_id}" in self._unsure

    async def pokemontcg(self, card_id: str, name: str, number: str, printed_total: int | None) -> str | None:
        """Foto da pokemontcg.io della carta internazionale con quel nome, numero e totale del set (None se non
        c'è, o se l'API non risponde: in quel caso la carta resta "non verificabile")."""
        key = f"ptcg:{card_id}"
        if card_id in self._ptcg:
            return self._ptcg[card_id]
        if not name or not number:
            return None
        query = f'name:"{name.replace(chr(34), "")}" number:{number.lstrip("0") or "0"}'
        async with self._ptcg_sem:
            try:
                resp = await self._http.get(PTCG_API, params={"q": query, "select": "id,number,set,images",
                                                              "pageSize": "50"}, timeout=15.0)
            except Exception as exc:
                log.info("pokemontcg.io non risponde per %s: %s", card_id, exc)
                self._unsure.add(key)
                return None
        if resp.status_code >= 500 or resp.status_code == 429:
            self._unsure.add(key)
            return None
        cards = resp.json().get("data") or [] if resp.status_code == 200 else []
        if printed_total:
            cards = [c for c in cards if (c.get("set") or {}).get("printedTotal") == printed_total]
        found = {(c.get("images") or {}).get("small") for c in cards} - {None}
        url = found.pop() if len(found) == 1 else None   # più carte diverse possibili: meglio nessuna foto
        self._unsure.discard(key)
        self._ptcg[card_id] = url
        return url

    async def card(self, card_id: str, catalog_lang: str) -> str | None:
        base = card_base(card_id, catalog_lang)
        return base if base and await self.exists(base) else None

    async def fill(self, rows: list[dict], limit: int = 250) -> None:
        """Completa la foto delle carte (riepiloghi di ricerca o set) che non ne hanno una."""
        missing = [r for r in rows if not r.get("image")][:limit]
        found = await asyncio.gather(*(self.card(r["id"], r["catalog_lang"]) for r in missing))
        for r, base in zip(missing, found):
            if base:
                r["image"] = sized(base, "low")


resolver = ImageResolver()

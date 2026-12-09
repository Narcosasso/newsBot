"""Foto CardTrader per le carte che non ne hanno da altre fonti: scaricate e servite da noi.

CardTrader dà per ogni blueprint l'indirizzo dell'anteprima (…/preview_<file>.jpg, 180×251 px). Dallo stesso file
esiste la versione grande (…/show_<file>.jpg, 500×697 px). Si scaricano entrambe, una volta, e si servono da
/api/ct-images/<blueprint>/small|large: l'app non carica mai immagini dai server CardTrader.

Si scaricano solo le foto delle carte in collezione, nei desideri o seguite che non hanno una foto da TCGdex,
Scrydex o pokemontcg.io (un centinaio di KB per carta nel database). L'indirizzo dell'anteprima arriva con il
catalogo; per le espansioni sincronizzate prima che si salvasse, si richiede l'export (solo GET).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Iterable

import httpx
from sqlalchemy.orm import Session, sessionmaker

from cardbot.db import CollectionItem, CtBlueprint, CtImage, Tracking, TrackingTarget, utcnow
from cardbot.prices.cardtrader import CardTraderClient

log = logging.getLogger(__name__)

PATH = "/api/ct-images/"
MAX_PER_RUN = 200
RETRY_MISSING = timedelta(days=30)
MAX_BYTES = 2_000_000
PAUSE = 0.25          # secondi fra un download e l'altro: poche foto, nessuna fretta
INDEX_TTL = 600.0     # secondi: l'app rilegge dal database quali foto ci sono


def is_ct(url: str | None) -> bool:
    return bool(url) and url.startswith(PATH)


def ct_sized(url: str, quality: str) -> str:
    """/api/ct-images/123 (o …/small, …/large) -> …/small per le miniature, …/large per la pagina carta."""
    base = re.sub(r"/(small|large)$", "", url)
    return f"{base}/{'large' if quality == 'high' else 'small'}"


def variant_urls(image_url: str) -> tuple[str, str]:
    """(piccola, grande) dall'indirizzo dell'anteprima. Si usa www.cardtrader.com, che serve gli stessi file."""
    url = re.sub(r"^https?://(www\.)?cardtrader\.com/", "https://www.cardtrader.com/", image_url)
    head, _, name = url.rpartition("/")
    name = re.sub(r"^(preview_|show_)", "", name)
    return f"{head}/preview_{name}", f"{head}/show_{name}"


def _is_image(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def product_ids(card: dict[str, Any]) -> list[int]:
    """Tutti gli idProduct Cardmarket di una carta TCGdex (prezzo della carta e delle varianti)."""
    found: list[int] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            cm = node.get("cardmarket")
            if isinstance(cm, dict) and isinstance(cm.get("idProduct"), int) and cm["idProduct"] not in found:
                found.append(cm["idProduct"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk({k: v for k, v in card.items() if k in ("pricing", "variants_detailed", "variants")})
    return found


# --- quali foto servono -------------------------------------------------------------------------------------------

def wanted_products(session: Session) -> set[int]:
    """Prodotti Cardmarket di carte in collezione, nei desideri o seguite senza una foto."""
    items = {pid for (pid,) in session.query(CollectionItem.id_product)
             .filter(CollectionItem.image.is_(None), CollectionItem.id_product.isnot(None))}
    # una carta seguita non ha una foto salvata: si guarda se la stessa carta in collezione ce l'ha
    with_photo = {pid for (pid,) in session.query(CollectionItem.id_product)
                  .filter(CollectionItem.image.isnot(None), CollectionItem.id_product.isnot(None))}
    tracked = {pid for (pid,) in session.query(TrackingTarget.id_product).join(Tracking)
               .filter(Tracking.active.is_(True), TrackingTarget.id_product.isnot(None))}
    return items | (tracked - with_photo)


def due_blueprints(session: Session, products: Iterable[int], now: datetime) -> list[CtBlueprint]:
    """Blueprint da scaricare: mai scaricati, o senza foto da più di RETRY_MISSING."""
    products = list(products)
    if not products:
        return []
    rows = session.query(CtBlueprint).filter(CtBlueprint.id_product.in_(products)).all()
    done = {i.blueprint_id: i for i in session.query(CtImage)
            .filter(CtImage.blueprint_id.in_({r.blueprint_id for r in rows}))}
    out, seen = [], set()
    for r in rows:
        if r.blueprint_id in seen:
            continue
        seen.add(r.blueprint_id)
        img = done.get(r.blueprint_id)
        fetched = img.fetched_at if img and img.fetched_at.tzinfo else (img.fetched_at.replace(tzinfo=now.tzinfo)
                                                                        if img else None)
        if img is None or (img.status != "ok" and now - fetched > RETRY_MISSING):
            out.append(r)
    return out


@dataclass
class ImageReport:
    downloaded: int = 0
    missing: int = 0
    exports: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        text = (f"Foto CardTrader: {self.downloaded} scaricate, {self.missing} non disponibili"
                f", {self.exports} export riletti per l'indirizzo")
        return text + (f", errori: {'; '.join(self.errors[:5])}" if self.errors else "")


async def _fetch(http: httpx.AsyncClient, url: str) -> tuple[bytes, str] | None:
    resp = await http.get(url)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    data = resp.content
    kind = _is_image(data)
    if kind is None or len(data) > MAX_BYTES:
        return None
    return data, kind


async def download_images(sessions: sessionmaker[Session], client: CardTraderClient,
                          http: httpx.AsyncClient | None = None, now: datetime | None = None,
                          limit: int = MAX_PER_RUN, pause: float = PAUSE) -> ImageReport:
    now = now or utcnow()
    report = ImageReport()
    own = http is None
    http = http or httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers={"User-Agent": "cardbot/0.1"})
    try:
        with sessions() as session:
            due = due_blueprints(session, wanted_products(session), now)[:limit]
            # Espansioni sincronizzate prima che si salvasse l'indirizzo della foto: si rilegge il loro export.
            stale = sorted({r.expansion_id for r in due if not r.image_url})
        for expansion_id in stale:
            try:
                blueprints = await client.blueprints(expansion_id)
                report.exports += 1
            except Exception as exc:
                report.errors.append(f"export {expansion_id}: {exc}")
                continue
            urls = {bp["id"]: bp.get("image_url") for bp in blueprints if isinstance(bp, dict)}
            with sessions() as session:
                for row in session.query(CtBlueprint).filter_by(expansion_id=expansion_id):
                    if urls.get(row.blueprint_id):
                        row.image_url = urls[row.blueprint_id][:300]
                session.commit()
        with sessions() as session:
            due = [(r.blueprint_id, r.image_url) for r in due_blueprints(session, wanted_products(session), now)
                   [:limit]]
        for blueprint_id, image_url in due:
            small = large = None
            kind = None
            if image_url:
                small_url, large_url = variant_urls(image_url)
                try:
                    got_small = await _fetch(http, small_url)
                    got_large = await _fetch(http, large_url)
                except httpx.HTTPError as exc:   # rete o 5xx: si riproverà al prossimo giro, senza segnarla
                    report.errors.append(f"{blueprint_id}: {exc.__class__.__name__}")
                    continue
                if got_small or got_large:
                    small = (got_small or got_large)[0]
                    large = (got_large or got_small)[0]
                    kind = (got_small or got_large)[1]
            with sessions() as session:
                row = session.get(CtImage, blueprint_id) or CtImage(blueprint_id=blueprint_id)
                row.status, row.small, row.large = ("ok" if small else "missing"), small, large
                row.content_type, row.source, row.fetched_at = kind, (image_url or "")[:300] or None, now
                session.merge(row)
                session.commit()
            if small:
                report.downloaded += 1
            else:
                report.missing += 1
            if pause:
                await asyncio.sleep(pause)
    finally:
        if own:
            await http.aclose()
    index.invalidate()
    return report


# --- nella catena delle foto --------------------------------------------------------------------------------------

class CtImageIndex:
    """Prodotto Cardmarket -> blueprint con una foto CardTrader salvata. Riletto dal database ogni INDEX_TTL."""

    def __init__(self) -> None:
        self._sessions: sessionmaker[Session] | None = None
        self._map: dict[int, int] = {}
        self._loaded: float | None = None   # None = da rileggere (monotonic può partire da 0 su una macchina appena accesa)

    def bind(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions
        self.invalidate()

    def invalidate(self) -> None:
        self._loaded = None

    def _refresh(self) -> None:
        if self._sessions is None or (self._loaded is not None and time.monotonic() - self._loaded < INDEX_TTL):
            return
        try:
            with self._sessions() as session:
                rows = (session.query(CtBlueprint.id_product, CtBlueprint.blueprint_id)
                        .join(CtImage, CtImage.blueprint_id == CtBlueprint.blueprint_id)
                        .filter(CtImage.status == "ok").all())
        except Exception as exc:   # tabella non ancora creata, database non raggiungibile: nessuna foto
            log.info("Foto CardTrader non disponibili: %s", exc)
            rows = []
        self._map = {pid: bp for pid, bp in rows}
        self._loaded = time.monotonic()

    def url_for(self, products: Iterable[int]) -> str | None:
        self._refresh()
        for pid in products:
            if pid in self._map:
                return f"{PATH}{self._map[pid]}"
        return None


index = CtImageIndex()

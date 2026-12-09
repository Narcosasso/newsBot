"""Mappa carta -> blueprint CardTrader, tramite i card_market_ids dei blueprint (id prodotto Cardmarket).

Le carte di PokeVault conoscono già il loro prodotto Cardmarket (id_product): basta esportare i blueprint di ogni
espansione CardTrader (una richiesta per espansione) e salvare le coppie (blueprint, prodotto).

La prima volta le espansioni Pokémon sono circa 900: si esportano a blocchi (MAX_EXPANSIONS_PER_RUN per giro), poi
solo le espansioni nuove, quelle recenti una volta al giorno (CardTrader aggiunge carte alle uscite nuove) e tutte
le altre una volta al mese.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from cardbot.alerts.tracking import PSA10
from cardbot.db import CollectionItem, CtBlueprint, CtExpansion, Tracking, TrackingTarget, utcnow
from cardbot.prices.cardtrader import CardTraderClient, CardTraderError

log = logging.getLogger(__name__)

MAX_EXPANSIONS_PER_RUN = 300
RECENT_EXPANSIONS = 15                 # le ultime uscite: blueprint riletti una volta al giorno
RECENT_REFRESH = timedelta(hours=20)
FULL_REFRESH = timedelta(days=30)


@dataclass
class CatalogReport:
    expansions: int = 0
    synced: list[str] = field(default_factory=list)
    blueprints: int = 0
    pending: int = 0          # espansioni mai esportate, rimandate al giro dopo
    errors: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return self.pending == 0


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def _due(expansions: list[CtExpansion], now: datetime, limit: int) -> list[CtExpansion]:
    never = sorted((e for e in expansions if e.synced_at is None), key=lambda e: -e.id)
    recent_ids = {e.id for e in sorted(expansions, key=lambda e: -e.id)[:RECENT_EXPANSIONS]}
    stale = sorted((e for e in expansions if e.synced_at is not None and (
        now - _aware(e.synced_at) >= (RECENT_REFRESH if e.id in recent_ids else FULL_REFRESH))),
        key=lambda e: _aware(e.synced_at))
    return (never + stale)[:limit]


def blueprint_rows(expansion_id: int, blueprints: list[dict]) -> list[CtBlueprint]:
    rows, seen = [], set()
    for bp in blueprints:
        number = (bp.get("fixed_properties") or {}).get("collector_number")
        for pid in bp.get("card_market_ids") or []:
            if not isinstance(pid, int) or (bp["id"], pid) in seen:
                continue
            seen.add((bp["id"], pid))
            image = bp.get("image_url") or ((bp.get("image") or {}).get("url"))
            rows.append(CtBlueprint(blueprint_id=bp["id"], expansion_id=expansion_id, id_product=pid,
                                    name=(bp.get("name") or "")[:200], number=(str(number)[:32] if number else None),
                                    image_url=image[:300] if isinstance(image, str) else None))
    return rows


async def sync_catalog(session: Session, client: CardTraderClient, now: datetime | None = None,
                       limit: int = MAX_EXPANSIONS_PER_RUN) -> CatalogReport:
    """Aggiorna espansioni e blueprint. Fa commit dopo ogni espansione (un errore non perde il lavoro fatto)."""
    now = now or utcnow()
    report = CatalogReport()
    known = {e.id: e for e in session.query(CtExpansion).all()}
    for e in await client.expansions():
        row = known.get(e["id"])
        if row is None:
            row = CtExpansion(id=e["id"], code=(e.get("code") or "")[:32], name=(e.get("name") or "")[:200],
                              blueprints=0)
            session.add(row)
            known[e["id"]] = row
        else:
            row.code, row.name = (e.get("code") or "")[:32], (e.get("name") or "")[:200]
    session.commit()
    expansions = list(known.values())
    report.expansions = len(expansions)
    for exp in _due(expansions, now, limit):
        try:
            blueprints = await client.blueprints(exp.id)
        except CardTraderError as exc:
            if exc.status != 404:
                log.warning("Blueprint dell'espansione %s non letti: %s", exp.id, exc)
                report.errors.append(f"{exp.name}: {exc}")
                continue
            blueprints = []    # espansione senza carte esportabili (es. solo prodotti sigillati)
        except Exception as exc:   # un'espansione che non risponde non ferma le altre
            log.warning("Blueprint dell'espansione %s non letti: %s", exp.id, exc)
            report.errors.append(f"{exp.name}: {exc}")
            continue
        rows = blueprint_rows(exp.id, blueprints)
        session.query(CtBlueprint).filter_by(expansion_id=exp.id).delete()
        session.add_all(rows)
        exp.blueprints, exp.synced_at = len(rows), now
        session.commit()
        report.synced.append(exp.name)
        report.blueprints += len(rows)
    report.pending = session.query(CtExpansion).filter(CtExpansion.synced_at.is_(None)).count()
    return report


@dataclass
class Unmatched:
    name: str
    where: str            # "collezione", "lista desideri", "carta seguita"
    card_id: str
    catalog_lang: str
    id_product: int | None
    reason: str


def unmatched_cards(session: Session) -> list[Unmatched]:
    """Carte di collezioni, liste desideri e carte seguite che non hanno un blueprint CardTrader."""
    mapped = {pid for (pid,) in session.query(CtBlueprint.id_product).distinct()}
    out: dict[tuple, Unmatched] = {}

    def check(name: str, where: str, card_id: str, catalog_lang: str, pid: int | None) -> None:
        if pid is not None and pid in mapped:
            return
        reason = "nessun prodotto Cardmarket noto" if pid is None else "nessun blueprint CardTrader per questo prodotto"
        out.setdefault((card_id, catalog_lang, pid), Unmatched(name, where, card_id, catalog_lang, pid, reason))

    for item in session.query(CollectionItem).all():
        where = "lista desideri" if item.collection.kind == "wishlist" else "collezione"
        label = " · ".join(x for x in (item.name, item.set_name, item.number_label) if x)
        check(label, where, item.card_id, item.catalog_lang, item.id_product)
    targets = (session.query(TrackingTarget).join(Tracking)
               .filter(Tracking.active.is_(True), TrackingTarget.active.is_(True), TrackingTarget.source != PSA10))
    for t in targets:
        check(t.tracking.label, "carta seguita", t.card_id, t.catalog_lang, t.id_product)
    return sorted(out.values(), key=lambda u: (u.where, u.name))

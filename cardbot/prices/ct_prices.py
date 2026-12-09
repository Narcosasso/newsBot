"""Prezzi CardTrader per lingua, condizione e reverse, separando CardTrader Zero dagli altri venditori.

Ogni 6 ore (job dei prezzi) si legge il marketplace con una richiesta per (espansione, lingua), solo per le
espansioni in cui ci sono carte in collezione, nella lista desideri o seguite, e si salvano minimo, mediana e
numero di offerte dei soli blueprint di quelle carte. Dopo 7 giorni le letture di ogni giorno diventano una riga.

Offerte escluse dal calcolo: gradate, firmate, alterate e prima edizione (prezzi di un'altra cosa) e quelle non
in euro. CardTrader Zero: offerte di venditori con `can_sell_via_hub`.
"""

from __future__ import annotations

import logging
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from cardbot.alerts.tracking import PSA10
from cardbot.db import CollectionItem, CtBlueprint, CtPrice, JobState, Tracking, TrackingTarget, utcnow
from cardbot.prices.cardtrader import CardTraderClient

log = logging.getLogger(__name__)

ROME = ZoneInfo("Europe/Rome")
STATE_KEY = "cardtrader_prices"
MIN_INTERVAL = timedelta(hours=5)      # schedulato ogni 6 ore: un rilancio manuale non aggiunge letture
KEEP_RAW = timedelta(days=7)
KEEP_DAYS = timedelta(days=400)   # il grafico arriva a 1 anno: oltre, i valori giornalieri si cancellano

CONDITIONS = {"Mint": "MT", "Near Mint": "NM", "Slightly Played": "SP", "Moderately Played": "MP",
              "Played": "PL", "Poor": "PO"}
# Condizione della copia (scala Cardmarket) -> scala CardTrader.
FROM_CARDMARKET = {"MT": "MT", "NM": "NM", "EX": "SP", "GD": "MP", "LP": "PL", "PL": "PL", "PO": "PO"}
# Lingua di stampa (codici PokeVault) -> pokemon_language di CardTrader.
LANG_TO_CT = {"it": "it", "en": "en", "de": "de", "fr": "fr", "es": "es", "pt": "pt", "ja": "jp", "ko": "kr",
              "zh": "zh-TW"}
LANG_FROM_CT = {v: k for k, v in LANG_TO_CT.items()}


def ct_lang(lang: str) -> str | None:
    return LANG_TO_CT.get(lang)


def _item_langs(lang: str, catalog_lang: str) -> set[str]:
    if lang == "any":   # lista desideri senza lingua scelta
        return {"jp"} if catalog_lang == "ja" else {"it", "en"}
    code = ct_lang(lang)
    return {code} if code else set()


def wanted(session: Session) -> tuple[dict[int, set[str]], set[int]]:
    """({espansione CardTrader: lingue}, blueprint da salvare) per carte in collezione, desideri e seguite."""
    langs_by_product: dict[int, set[str]] = defaultdict(set)
    for item in session.query(CollectionItem).filter(CollectionItem.id_product.isnot(None)):
        langs_by_product[item.id_product] |= _item_langs(item.lang, item.catalog_lang)
    targets = (session.query(TrackingTarget).join(Tracking)
               .filter(Tracking.active.is_(True), TrackingTarget.active.is_(True), TrackingTarget.source != PSA10,
                       TrackingTarget.id_product.isnot(None)))
    for t in targets:
        langs_by_product[t.id_product] |= {c for x in t.langs.split(",") if (c := ct_lang(x.strip()))}
    by_expansion: dict[int, set[str]] = defaultdict(set)
    blueprints: set[int] = set()
    if not langs_by_product:
        return {}, set()
    for bp in session.query(CtBlueprint).filter(CtBlueprint.id_product.in_(list(langs_by_product))):
        langs = langs_by_product[bp.id_product]
        if langs:
            by_expansion[bp.expansion_id] |= langs
            blueprints.add(bp.blueprint_id)
    return dict(by_expansion), blueprints


Key = tuple[str, str, bool, bool]   # (lingua, condizione, reverse, zero)


def summarize(offers: list[dict], lang: str) -> dict[Key, tuple[float, float, int]]:
    """{(lingua, condizione, reverse, zero): (minimo, mediana, offerte)} per le offerte valide di un blueprint."""
    prices: dict[Key, list[float]] = defaultdict(list)
    for o in offers:
        props = o.get("properties_hash") or {}
        price = o.get("price") or {}
        if o.get("graded") or props.get("signed") or props.get("altered") or props.get("first_edition"):
            continue
        if price.get("currency") != "EUR" or not price.get("cents"):
            continue
        if props.get("pokemon_language", "en") != lang:
            continue
        cond = CONDITIONS.get(props.get("condition", ""))
        if cond is None:
            continue
        zero = bool((o.get("user") or {}).get("can_sell_via_hub"))
        prices[(lang, cond, bool(props.get("pokemon_reverse")), zero)].append(price["cents"] / 100)
    return {k: (min(v), round(statistics.median(v), 2), len(v)) for k, v in prices.items()}


@dataclass
class SnapshotReport:
    status: str = ""
    requests: int = 0
    rows: int = 0
    blueprints: int = 0
    compacted: int = 0
    pruned: int = 0
    errors: list[str] = field(default_factory=list)


async def take_snapshot(sessions: sessionmaker[Session], client: CardTraderClient, now: datetime | None = None,
                        force: bool = False) -> SnapshotReport:
    now = (now or utcnow()).replace(second=0, microsecond=0)
    report = SnapshotReport()
    with sessions() as session:
        state = session.get(JobState, STATE_KEY) or JobState(key=STATE_KEY, value={})
        last = (state.value or {}).get("last")
        if not force and last and now - datetime.fromisoformat(last) < MIN_INTERVAL:
            report.status = f"lettura recente ({last}): salto"
            return report
        plan, blueprints = wanted(session)
    if not plan:
        report.status = "nessuna carta collegata a CardTrader"
        return report
    seen: set[int] = set()
    for expansion_id, langs in sorted(plan.items()):
        for lang in sorted(langs):
            try:
                products = await client.products(expansion_id, lang)
                report.requests += 1
            except Exception as exc:   # un'espansione non disponibile non ferma le altre
                log.warning("Offerte CardTrader non lette (espansione %s, %s): %s", expansion_id, lang, exc)
                report.errors.append(f"{expansion_id}/{lang}: {exc}")
                continue
            rows = []
            for key, offers in products.items():
                bp = int(key)
                if bp not in blueprints:
                    continue
                seen.add(bp)
                for (lg, cond, rev, zero), (low, median, n) in summarize(offers, lang).items():
                    rows.append(CtPrice(blueprint_id=bp, lang=lg, condition=cond, reverse=rev, zero=zero,
                                        period="6h", taken_at=now, low=low, median=median, offers=n))
            # Le espansioni grandi (es. 57.000 offerte) pesano 300 MB in memoria: si libera la risposta prima di
            # chiedere la successiva, così il picco resta quello di una sola espansione.
            del products
            with sessions() as session:
                session.add_all(rows)
                session.commit()
            report.rows += len(rows)
    with sessions() as session:
        report.compacted = compact(session, now)
        report.pruned = prune(session, now)
        state = session.get(JobState, STATE_KEY) or JobState(key=STATE_KEY, value={})
        state.value = {"last": now.isoformat()}
        session.merge(state)
        session.commit()
    report.blueprints = len(seen)
    report.status = "ok" if not report.errors else "parziale"
    return report


def _day_start_utc(day: date) -> datetime:
    return datetime.combine(day, time(0, 0), ROME).astimezone(UTC)


def prune(session: Session, now: datetime) -> int:
    """Cancella i valori giornalieri più vecchi di KEEP_DAYS: lo spazio su Neon resta limitato. Non fa commit."""
    return (session.query(CtPrice).filter(CtPrice.period == "day", CtPrice.taken_at < now - KEEP_DAYS)
            .delete(synchronize_session=False))


def compact(session: Session, now: datetime) -> int:
    """Letture più vecchie di 7 giorni (giorni interi, ora italiana) -> una riga al giorno. Non fa commit."""
    cutoff = _day_start_utc((now - KEEP_RAW).astimezone(ROME).date())
    raw = session.query(CtPrice).filter(CtPrice.period == "6h", CtPrice.taken_at < cutoff).all()
    groups: dict[tuple, list[CtPrice]] = defaultdict(list)
    for r in raw:
        taken = r.taken_at if r.taken_at.tzinfo else r.taken_at.replace(tzinfo=UTC)
        groups[(r.blueprint_id, r.lang, r.condition, r.reverse, r.zero, taken.astimezone(ROME).date())].append(r)
    for (bp, lang, cond, rev, zero, day), rows in groups.items():
        session.add(CtPrice(blueprint_id=bp, lang=lang, condition=cond, reverse=rev, zero=zero, period="day",
                            taken_at=_day_start_utc(day) + timedelta(hours=12), low=min(r.low for r in rows),
                            median=round(statistics.median(r.median for r in rows), 2),
                            offers=round(statistics.mean(r.offers for r in rows))))
        for r in rows:
            session.delete(r)
    session.flush()
    return len(raw)


# --- storico per la pagina carta -----------------------------------------------------------------------------------

RANGES = {"1G": timedelta(days=1), "1S": timedelta(days=7), "1M": timedelta(days=30), "6M": timedelta(days=182),
          "1A": timedelta(days=365)}
DAILY_FROM = timedelta(days=30)   # da 1 mese in su un punto al giorno (le letture recenti sono ogni 6 ore)


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def history(session: Session, id_product: int, lang: str, condition: str = "NM", reverse: bool = False,
            zero: bool = True, metric: str = "median", range_key: str = "1M", now: datetime | None = None) -> dict:
    """Serie di una carta per la pagina carta. lang: codice PokeVault (it, en, ja...); condition: scala CardTrader."""
    now = now or utcnow()
    span = RANGES.get(range_key, RANGES["1M"])
    bps = [b for (b,) in session.query(CtBlueprint.blueprint_id).filter_by(id_product=id_product).distinct()]
    if not bps:
        return {"available": False, "reason": "Questa carta non è (ancora) collegata a CardTrader."}
    code = ct_lang(lang) or lang
    rows = (session.query(CtPrice).filter(CtPrice.blueprint_id.in_(bps), CtPrice.reverse.is_(reverse))
            .order_by(CtPrice.taken_at).all())
    if not rows:
        return {"available": False, "reason": "Nessun prezzo CardTrader salvato per questa carta: le letture "
                "partono quando la carta è in collezione, nella lista desideri o seguita."}
    langs = sorted({r.lang for r in rows}, key=lambda c: list(LANG_TO_CT.values()).index(c)
                   if c in LANG_TO_CT.values() else 99)
    conditions = [c for c in CONDITIONS.values() if any(r.lang == code and r.condition == c for r in rows)]
    series = [r for r in rows if r.lang == code and r.condition == condition and r.zero is zero]
    base = {"available": True, "langs": [LANG_FROM_CT.get(c, c) for c in langs], "conditions": conditions,
            "lang": lang, "condition": condition, "zero": zero, "metric": metric, "range": range_key}
    if not series:
        return base | {"points": [], "current": None, "change": None, "since": None, "complete": False,
                       "daily": False}
    value = (lambda r: r.low) if metric == "low" else (lambda r: r.median)
    start = now - span
    since = _utc(series[0].taken_at)
    last = series[-1]
    in_range = [r for r in series if _utc(r.taken_at) >= start]
    daily = span >= DAILY_FROM
    if daily:
        by_day: dict[date, list[float]] = defaultdict(list)
        for r in in_range:
            by_day[_utc(r.taken_at).astimezone(ROME).date()].append(value(r))
        points = [{"t": d.isoformat(), "value": round(min(v) if metric == "low" else statistics.median(v), 2)}
                  for d, v in sorted(by_day.items())]
        if points and _utc(last.taken_at) >= start and points[-1]["t"] == _utc(last.taken_at).astimezone(ROME).date().isoformat():
            points[-1]["value"] = value(last)   # oggi: l'ultima lettura, come il prezzo attuale mostrato sopra
    else:
        points = [{"t": _utc(r.taken_at).isoformat(), "value": value(r)} for r in in_range]
    change = None
    if len(points) >= 2 and points[0]["value"]:
        first, cur = points[0]["value"], value(last)
        change = {"abs": round(cur - first, 2), "pct": round((cur - first) / first * 100, 1)}
    return base | {
        "points": points, "daily": daily, "change": change,
        "current": {"value": value(last), "at": _utc(last.taken_at).isoformat(), "offers": last.offers},
        "since": since.astimezone(ROME).date().isoformat(), "complete": since <= start,
    }

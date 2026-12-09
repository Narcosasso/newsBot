"""Espansioni (serie e set con il completamento della collezione) e Pokédex (Pokémon posseduti)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import timedelta, timezone
from functools import lru_cache
from importlib import resources
from typing import Any, Callable

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session

from cardbot import images
from cardbot.catalog.base import Catalog
from cardbot.collections.service import refresh_items
from cardbot.db import Collection, CollectionItem, JobState, User, utcnow
from cardbot.web.custom_images import apply_custom
from cardbot.web.search import ZH, fill_missing_images, summary

log = logging.getLogger(__name__)
CATALOGS = {"en": "en", "ja": "ja", "zh": ZH, ZH: ZH}
HIDDEN_SERIES = {"tcgp"}  # Pokémon TCG Pocket: solo digitale
SERIES_FRESH = timedelta(hours=26)   # il job la rifà ogni notte; più vecchia si riaggiorna in sottofondo

# Set del catalogo mostrati come uno solo in Espansioni (solo presentazione: le carte restano nei loro set, con i
# loro id, prezzi, mappa CardTrader, collezioni e desideri). Il primo è il set principale, gli altri diventano
# sezioni dentro di lui. 30th Celebration: 161 carte + 30 Classic Collection = 191 (anche Cardmarket le ha in
# un'unica espansione da 191). Le 8 Energie base foil non sono in nessuna fonte (TCGdex, pokemontcg.io, Cardmarket).
SET_GROUPS: dict[str, dict[str, list[tuple[str, str | None]]]] = {
    "en": {"30th": [("30th", None), ("30th-c", "Classic Collection")]},
}


def group_of(cl: str, set_id: str) -> tuple[str, list[tuple[str, str | None]]] | None:
    """(set principale, membri) del gruppo che contiene il set, se ne fa parte."""
    for parent, members in SET_GROUPS.get(cl, {}).items():
        if any(m == set_id for m, _ in members):
            return parent, members
    return None


def merge_groups(series: list[dict[str, Any]], cl: str) -> list[dict[str, Any]]:
    """Elenco delle espansioni con i gruppi uniti: il principale somma i totali, gli altri membri spariscono."""
    groups = SET_GROUPS.get(cl, {})
    if not groups:
        return series
    by_id = {x["id"]: x for s in series for x in s["sets"]}
    hidden = {m for members in groups.values() for m, _ in members[1:]}
    out = []
    for s in series:
        sets = []
        for x in s["sets"]:
            if x["id"] in hidden and x["id"] not in groups:
                continue
            if x["id"] in groups:
                parts = [by_id[m] for m, _ in groups[x["id"]] if m in by_id]
                x = {**x, "total": sum(p.get("total") or p.get("official") or 0 for p in parts) or x.get("total"),
                     "members": [p["id"] for p in parts]}
            sets.append(x)
        if sets:
            out.append({**s, "sets": sets})
    return out


async def build_series(catalog: Catalog, cl: str) -> list[dict[str, Any]]:
    """Serie con i loro set (solo dati del catalogo, senza le carte possedute): una richiesta per serie."""
    series = [s for s in await catalog.list_series(cl) if s.get("id") not in HIDDEN_SERIES]
    details = await asyncio.gather(*(catalog.get_series(cl, s["id"]) for s in series))
    out = []
    for s, d in zip(series, details):
        sets = [{"id": x["id"], "name": x.get("name", x["id"]),
                 "logo": _logo(x.get("logo")) or images.logo_url(x["id"], cl),
                 "symbol": _logo(x.get("symbol")), "total": (x.get("cardCount") or {}).get("total"),
                 "official": (x.get("cardCount") or {}).get("official")}
                for x in reversed((d or {}).get("sets") or [])]
        if sets:
            out.append({"id": s["id"], "name": s.get("name", s["id"]), "logo": _logo(s.get("logo")),
                        "release_date": (d or {}).get("releaseDate"), "sets": sets})
    # Dalla serie più recente; "Varie" (promo e speciali) in fondo.
    out.sort(key=lambda s: (s["id"] == "misc", -(int((s["release_date"] or "0")[:4] or 0))))
    return out


def set_symbols(session: Session, langs: set[str]) -> dict[tuple[str, str], str]:
    """(catalog_lang, set_id) -> simbolo dell'espansione, dalla copia salvata dell'elenco (nessuna richiesta)."""
    out = {}
    for cl in langs:
        series, _ = load_series(session, cl)
        for s in series or []:
            for x in s["sets"]:
                if x.get("symbol"):
                    out[(cl, x["id"])] = x["symbol"]
    return out


def _series_key(cl: str) -> str:
    return f"catalog_series:{cl}"


def load_series(session: Session, cl: str) -> tuple[list[dict[str, Any]] | None, bool]:
    """Copia salvata dell'elenco delle espansioni e se è ancora fresca."""
    row = session.get(JobState, _series_key(cl))
    if row is None or not (row.value or {}).get("series"):
        return None, False
    updated = row.updated_at
    if updated is not None and updated.tzinfo is None:   # SQLite non conserva il fuso
        updated = updated.replace(tzinfo=timezone.utc)
    return row.value["series"], updated is not None and utcnow() - updated < SERIES_FRESH


def save_series(session: Session, cl: str, series: list[dict[str, Any]]) -> None:
    row = session.get(JobState, _series_key(cl))
    if row is None:
        row = JobState(key=_series_key(cl))
        session.add(row)
    row.value = {"series": series}
    row.updated_at = utcnow()


async def warm_series(sessions, catalog: Catalog, langs: tuple[str, ...] = ("en", "ja", ZH)) -> int:
    """Rilegge dal catalogo e salva l'elenco delle espansioni (job notturno e aggiornamento in sottofondo):
    chi apre Espansioni lo legge dal database, senza aspettare le richieste al catalogo."""
    done = 0
    for cl in langs:
        try:
            series = await build_series(catalog, cl)
        except Exception as exc:  # il catalogo non risponde: resta la copia di prima
            log.warning("Elenco espansioni %s non aggiornato: %s", cl, exc)
            continue
        if series:
            with sessions() as session:
                save_series(session, cl, series)
                session.commit()
            done += 1
    return done


@lru_cache(maxsize=1)
def pokedex() -> list[tuple[int, str, int]]:
    """(numero, nome, generazione) dei 1025 Pokémon (dati PokéAPI)."""
    raw = resources.files("cardbot").joinpath("data/pokedex.json").read_text(encoding="utf-8")
    return [tuple(x) for x in json.loads(raw)]


def owned_items(session: Session, user: User) -> list[CollectionItem]:
    """Carte possedute (escluse le liste desideri)."""
    return (session.query(CollectionItem).join(Collection)
            .filter(Collection.user_id == user.id, Collection.kind == "collection").all())


def owned_by_card(session: Session, user: User) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = defaultdict(int)
    for i in owned_items(session, user):
        out[(i.catalog_lang, i.card_id)] += i.quantity
    return out


def _logo(base: str | None) -> str | None:
    return f"{base}.webp" if base else None


def add_browse_routes(router: APIRouter, current_user: Callable, db: Callable, container: Callable) -> None:

    @router.get("/sets")
    async def list_sets(tasks: BackgroundTasks, lang: str = "en", user: User = Depends(current_user),
                        session: Session = Depends(db), c=Depends(container)) -> dict[str, Any]:
        cl = CATALOGS.get(lang, "en")
        series, fresh = load_series(session, cl)
        if series is None:   # prima volta in assoluto: dal catalogo, poi resta salvata
            series = await build_series(c.catalog, cl)
            save_series(session, cl, series)
            session.commit()
        elif not fresh:
            tasks.add_task(warm_series, c.sessions, c.catalog, (cl,))
        owned: dict[str, set[str]] = defaultdict(set)
        for i in owned_items(session, user):
            if i.catalog_lang == cl and i.set_id:
                group = group_of(cl, i.set_id)
                owned[group[0] if group else i.set_id].add(i.card_id)
        out = [{**s, "sets": [{**x, "owned": len(owned.get(x["id"], ()))} for x in s["sets"]]}
               for s in merge_groups(series, cl)]
        return {"series": out, "owned_sets": sum(1 for v in owned.values() if v)}

    @router.get("/sets/{lang}/{set_id}")
    async def get_set(lang: str, set_id: str, user: User = Depends(current_user), session: Session = Depends(db),
                      c=Depends(container)) -> dict[str, Any]:
        cl = CATALOGS.get(lang, lang)
        group = group_of(cl, set_id)
        members = group[1] if group else [(set_id, None)]
        if group:
            set_id = group[0]   # anche un vecchio link al set secondario apre il gruppo intero
        details = await asyncio.gather(*(c.catalog.get_set(cl, m) for m, _ in members))
        detail = details[0]
        if detail is None:
            raise HTTPException(404, "Espansione non trovata")
        parts = [(m, label, d) for (m, label), d in zip(members, details) if d is not None]
        ids = {m for m, _, _ in parts}
        mine = [i for i in owned_items(session, user) if i.catalog_lang == cl and i.set_id in ids]
        qty: dict[str, int] = defaultdict(int)
        for i in mine:
            qty[i.card_id] += i.quantity
        cards = await fill_missing_images(
            c.catalog, [summary(x, cl, d) for _, _, d in parts for x in d.get("cards") or []])
        for card in cards:
            card["owned"] = qty.get(card["id"], 0)
        apply_custom(session, user.id, cards, id_key="id")
        count = detail.get("cardCount") or {}
        sections = [{"id": m, "name": label or d.get("name") or m, "total": len(d.get("cards") or [])}
                    for m, label, d in parts]
        return {
            "id": detail["id"], "catalog_lang": cl, "name": detail.get("name"),
            "logo": _logo(detail.get("logo")) or images.logo_url(detail["id"], cl),
            "symbol": _logo(detail.get("symbol")), "serie": (detail.get("serie") or {}).get("name"),
            "code": (detail.get("abbreviation") or {}).get("official") or detail["id"],
            "release_date": detail.get("releaseDate"),
            "total": len(cards) if len(parts) > 1 else count.get("total") or len(cards),
            "official": count.get("official"), "owned_unique": len(qty), "owned_cards": sum(qty.values()),
            "owned_value": round(sum((i.unit_price or 0) * i.quantity for i in mine), 2), "cards": cards,
            "sections": sections if len(sections) > 1 else [],
        }

    @router.get("/pokedex")
    def get_pokedex(tasks: BackgroundTasks, user: User = Depends(current_user), session: Session = Depends(db),
                    c=Depends(container)) -> dict[str, Any]:
        items = owned_items(session, user)
        counts: dict[int, int] = defaultdict(int)
        missing = [i.id for i in items if i.dex_ids is None]
        for i in items:
            for n in filter(None, (i.dex_ids or "").split(",")):
                counts[int(n)] += i.quantity
        if missing:  # carte importate prima che salvassimo il numero Pokédex: si completa in background
            tasks.add_task(refresh_items, c.sessions, c.catalog, missing)
        dex = pokedex()
        return {"pokemon": [[n, name, gen, counts.get(n, 0)] for n, name, gen in dex],
                "owned_species": sum(1 for n, _, _ in dex if counts.get(n)), "total": len(dex),
                "pending": len(missing)}

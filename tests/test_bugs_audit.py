"""Bug trovati nell'audit (B1-B10): ogni test fallisce sul codice di prima e passa con la correzione.

I bug solo di interfaccia (B4 pagina carta, B5 segnaposto, B8 desktop, B9 riquadro valore, B10 carta non trovata)
si verificano con il giro nel browser descritto nel README: qui c'è la parte che riguarda il server.
"""

import asyncio
import csv
import io
from datetime import date, timedelta

import httpx
import pytest
import respx

from cardbot import images
from cardbot.catalog.tcgdex import TCGdexCatalog
from cardbot.collections.service import (
    collection_totals, get_or_create_collection, market_price, refresh_items, repair_scrydex_images, upsert_item,
)
from cardbot.db import Collection, CollectionItem, PriceHistory, User
from cardbot.images import BASE, ImageResolver
from cardbot.web.search import search
from cardbot.recognition.matcher import CardMatcher
from tests.conftest import FakeCatalog
from tests.test_app_api import logged, make_client  # noqa: F401 (fixture)

MEW = {"id": "mep-105", "localId": "105", "name": "Mew", "set": {"id": "mep", "name": "MEP Black Star Promos"},
       "variants": {"normal": False, "holo": True}}


class PromoCatalog(FakeCatalog):
    """Catalogo con una promo senza foto su TCGdex (come le MEP): la foto può arrivare solo dalla riserva."""

    async def get_card(self, lang, card_id):
        return MEW if card_id == "mep-105" else await super().get_card(lang, card_id)


def add(sessions, card_id="mep-105", image=None, **kw):
    with sessions() as s:
        col = s.query(Collection).filter_by(name="Test").one_or_none() or \
            get_or_create_collection(s, s.query(User).first(), "Test")
        item = upsert_item(s, col, card_id=card_id, catalog_lang="en", variant=kw.pop("variant", "holo"),
                           lang=kw.pop("lang", "it"), quantity=kw.pop("quantity", 1), name=kw.pop("name", card_id),
                           image=image, **kw)
        s.commit()
        return item.id, col.id


def offline_resolver():
    """Scrydex che non risponde (timeout, rete assente)."""
    def boom(request):
        raise httpx.ConnectTimeout("timeout", request=request)
    return ImageResolver(httpx.AsyncClient(transport=httpx.MockTransport(boom)))


# --- B1: foto cancellate quando Scrydex non risponde, e mai più cercate -------------------------------------

async def test_b1_refresh_keeps_the_photo_when_the_check_fails(make_client, monkeypatch):
    _, sessions = logged(make_client)
    item_id, _ = add(sessions, image=f"{BASE}/mep-105/small")
    monkeypatch.setattr(images, "resolver", offline_resolver())
    await refresh_items(sessions, PromoCatalog(), [item_id])
    with sessions() as s:
        assert s.get(CollectionItem, item_id).image == f"{BASE}/mep-105/small"


async def test_b1_repair_does_not_remove_photos_it_could_not_check(make_client, monkeypatch):
    _, sessions = logged(make_client)
    item_id, _ = add(sessions, image=f"{BASE}/mep-105/small")
    monkeypatch.setattr(images, "resolver", offline_resolver())
    assert await repair_scrydex_images(sessions) == 0
    with sessions() as s:
        assert s.get(CollectionItem, item_id).image == f"{BASE}/mep-105/small"


@respx.mock
async def test_b1_missing_photos_are_searched_again(make_client, monkeypatch):
    from cardbot.collections.service import repair_missing_images

    _, sessions = logged(make_client)
    item_id, _ = add(sessions, image=None)
    respx.head(f"{BASE}/mep-105/small").mock(
        return_value=httpx.Response(200, headers={"etag": '"cfvNQxD_evhi"', "content-length": "51905"}))
    monkeypatch.setattr(images, "resolver", ImageResolver(httpx.AsyncClient()))
    assert await repair_missing_images(sessions, PromoCatalog()) == 1
    with sessions() as s:
        assert s.get(CollectionItem, item_id).image == f"{BASE}/mep-105/small"


def test_b1_missing_photo_report_counts_each_card_once():
    from cardbot.jobs.images import report

    rows = [(CollectionItem(catalog_lang="en", card_id="mep-105", name="Mew", set_name="MEP", number_label="105"),
             "collection"),
            (CollectionItem(catalog_lang="en", card_id="mep-105", name="Mew", set_name="MEP", number_label="105"),
             "collection"),
            (CollectionItem(catalog_lang="ja", card_id="M5-050", name="カラマネロ", set_name="アビスアイ"), "wishlist")]
    text = report(rows)
    assert text.splitlines()[0] == "Carte senza foto: 2 (3 righe)"
    assert "In collezione: 1" in text and "Nei desideri: 1" in text
    assert "Per espansione: MEP 1, アビスアイ 1" in text


# --- B2: il grafico del valore contava le carte aggiunte come guadagno ---------------------------------------
# Regola: le carte di oggi ai prezzi di ogni giorno; prima del primo prezzo noto di una carta vale quel prezzo
# (giorni segnati come stimati); l'ultimo punto è oggi ed è uguale al valore mostrato in alto.

def value_history(*a, **kw):
    from cardbot.collections.service import value_history
    return value_history(*a, **kw)


@pytest.fixture
def on_day(monkeypatch):
    """Fissa "oggi" per lo storico del valore."""
    from cardbot.collections import service

    def set_day(d):
        monkeypatch.setattr(service, "today", lambda: d)
    return set_day


def history(s, pid, day, trend, holo_trend=None):
    s.add(PriceHistory(id_product=pid, fields="base", day=day, trend=trend))
    if holo_trend is not None:
        s.add(PriceHistory(id_product=pid, fields="holo", day=day, trend=holo_trend))


def priced(s, item_id, pid, unit_price):
    item = s.get(CollectionItem, item_id)
    item.id_product, item.unit_price = pid, unit_price


D0 = date(2026, 11, 17)


def test_b2_value_history_uses_todays_cards_at_each_days_prices(make_client, on_day):
    _, sessions = logged(make_client)
    on_day(D0 + timedelta(days=3))
    a, _ = add(sessions, card_id="a-1", quantity=2, variant="normal")
    b, col_id = add(sessions, card_id="b-1", variant="normal")
    with sessions() as s:
        priced(s, a, 1, 10.0)
        priced(s, b, 2, 103.0)
        for i in range(3):  # la carta b è stata aggiunta per ultima, ma il suo prezzo esiste da prima
            history(s, 1, D0 + timedelta(days=i), 10.0)
            history(s, 2, D0 + timedelta(days=i), 100.0 + i)
        s.commit()
        col = s.get(Collection, col_id)
        out = value_history(s, col.items)
        assert [p["value"] for p in out["points"]] == [120.0, 121.0, 122.0, 123.0]   # prima: da 20 € a 123 €
        assert out["points"][-1]["value"] == collection_totals(col.items)["value"]
        assert out["estimated_cards"] == 0 and out["estimated_until"] is None
        assert not any(p["estimated"] for p in out["points"])


def test_b2_before_its_first_price_a_card_counts_at_that_price_and_is_flagged(make_client, on_day):
    _, sessions = logged(make_client)
    on_day(D0 + timedelta(days=3))
    a, _ = add(sessions, card_id="a-1", variant="normal")
    b, _ = add(sessions, card_id="b-1", variant="normal")
    c, col_id = add(sessions, card_id="c-1", variant="normal")        # nessuno storico: solo il prezzo di oggi
    d, _ = add(sessions, card_id="d-1", variant="normal")              # nessun prezzo: non conta, come in alto
    with sessions() as s:
        priced(s, a, 1, 6.0)
        priced(s, b, 2, 55.0)
        priced(s, c, None, 300.0)
        for i in range(3):
            history(s, 1, D0 + timedelta(days=i), 5.0)
        history(s, 2, D0 + timedelta(days=2), 50.0)                   # prezzo noto solo dal terzo giorno
        s.commit()
        col = s.get(Collection, col_id)
        out = value_history(s, col.items)
        assert [p["value"] for p in out["points"]] == [355.0, 355.0, 355.0, 361.0]
        assert [p["estimated"] for p in out["points"]] == [True, True, True, False]
        assert out["estimated_cards"] == 2
        assert out["estimated_until"] == (D0 + timedelta(days=3)).isoformat()   # la c è stimata fino a oggi
        assert out["points"][-1]["value"] == collection_totals(col.items)["value"]
        # Senza la carta c (solo oggi) la stima finisce quando arriva il primo prezzo della b.
        b_only = value_history(s, [i for i in col.items if i.card_id != "c-1"])
        assert b_only["estimated_until"] == (D0 + timedelta(days=2)).isoformat()
        assert [p["estimated"] for p in b_only["points"]] == [True, True, False, False]


def test_b2_a_gap_in_the_middle_uses_the_last_known_price(make_client, on_day):
    _, sessions = logged(make_client)
    on_day(D0 + timedelta(days=3))
    a, _ = add(sessions, card_id="a-1", variant="normal")
    b, col_id = add(sessions, card_id="b-1", variant="normal")
    with sessions() as s:
        priced(s, a, 1, 1.0)
        priced(s, b, 2, 9.0)
        for i in range(3):
            history(s, 1, D0 + timedelta(days=i), 1.0)
        history(s, 2, D0, 7.0)
        history(s, 2, D0 + timedelta(days=2), 8.0)                    # manca il secondo giorno
        s.commit()
        out = value_history(s, s.get(Collection, col_id).items)
    assert [p["value"] for p in out["points"]] == [8.0, 8.0, 9.0, 10.0]
    assert [p["estimated"] for p in out["points"]] == [False, True, False, False]


def test_b2_reverse_cards_use_the_holo_fields_like_the_current_price(make_client, on_day):
    _, sessions = logged(make_client)
    on_day(D0 + timedelta(days=1))
    item_id, col_id = add(sessions, card_id="r-1", variant="reverse")
    with sessions() as s:
        priced(s, item_id, 7, 4.5)
        history(s, 7, D0, 1.0, holo_trend=4.0)
        s.commit()
        assert value_history(s, s.get(Collection, col_id).items)["points"][0]["value"] == 4.0


def test_b2_collection_api_returns_the_history_ending_at_the_total(make_client, on_day):
    client, sessions = logged(make_client)
    on_day(D0 + timedelta(days=2))
    item_id, col_id = add(sessions, card_id="a-1", variant="normal", quantity=3)
    with sessions() as s:
        priced(s, item_id, 1, 4.0)
        history(s, 1, D0, 2.0)
        history(s, 1, D0 + timedelta(days=1), 3.0)
        s.commit()
    data = client.get(f"/api/collections/{col_id}").json()
    assert [p["value"] for p in data["history"]] == [6.0, 9.0, 12.0]
    assert data["history"][-1]["value"] == data["value"]
    assert data["history_estimated"] == 0 and data["history_estimated_until"] is None


# --- B3: "154/128" (solo numero e totale) non trovava niente ------------------------------------------------

async def test_b3_search_by_number_and_set_total(catalog):
    found = await search(catalog, CardMatcher(catalog), "199/165")
    assert "sv03.5-199" in [r["id"] for r in found]
    found = await search(catalog, CardMatcher(catalog), "154/128")
    assert [r["id"] for r in found] == ["30th-154"]


# --- B6: nessun export della collezione ---------------------------------------------------------------------

def test_b6_export_csv(make_client):
    client, sessions = logged(make_client)
    a, _ = add(sessions, card_id="sv03.5-199", name="Charizard ex", quantity=2, set_name="151")
    _, col_id = add(sessions, card_id="xy-1", name="Flabébé", set_name="Fiamme Fantasma")
    with sessions() as s:
        item = s.get(CollectionItem, a)
        item.unit_price, item.number_label, item.set_id = 305.81, "199/165", "sv03.5"
        item.rarity = "Special illustration rare"
        s.commit()
    r = client.get(f"/api/collections/{col_id}/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8")
    assert text.startswith("﻿")                                  # Excel riconosce l'UTF-8
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿")), delimiter=";"))
    by_name = {row["Nome"]: row for row in rows}
    assert set(by_name) == {"Charizard ex", "Flabébé"}
    cz = by_name["Charizard ex"]
    assert (cz["Numero"], cz["Totale set"], cz["Quantità"]) == ("199", "165", "2")   # niente "199/165" (Excel → data)
    assert cz["Prezzo unitario (€)"] == "305,81" and cz["Valore (€)"] == "611,62"
    assert by_name["Flabébé"]["Prezzo unitario (€)"] == ""            # senza prezzo: vuoto, non 0
    assert cz["Rarità"] == "Rara illustrazione speciale"


def test_rarity_table_matches_the_app():
    import json
    import re
    from pathlib import Path

    from cardbot.rarity import RARITY_IT, rarity_it

    ts = (Path(__file__).parents[1] / "web/src/format.ts").read_text(encoding="utf-8")
    body = re.search(r"const RARITY_IT[^{]*\{(.*?)\};", ts, re.S).group(1)
    assert json.loads("{" + body.strip().rstrip(",") + "}") == RARITY_IT
    assert rarity_it("Illustration rare") == "Rara illustrazione" and rarity_it("weird new") == "Weird new"
    assert rarity_it(None) == ""


def test_b6_export_is_only_for_the_owner(make_client):
    client, sessions = logged(make_client)
    assert client.get("/api/collections/999/export.csv").status_code == 404


# --- B7: /api/sets lento alla prima apertura (20 richieste in fila a 5 al secondo) ---------------------------

async def test_b7_catalog_allows_a_short_burst(monkeypatch):
    waits = []
    real_sleep = asyncio.sleep

    async def sleep(t):
        waits.append(t)
        await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"id": req.url.path}))
    cat = TCGdexCatalog(max_rps=5, client=httpx.AsyncClient(transport=transport))
    await asyncio.gather(*(cat.get_series("en", f"s{i}") for i in range(15)))
    assert sum(waits) < 0.5          # prima: 14 attese da 0,2 s = 2,8 s
    waits.clear()
    await asyncio.gather(*(cat.get_series("en", f"t{i}") for i in range(30)))
    assert sum(waits) >= 2.0         # finito lo slancio, il limite di 5 al secondo resta


def test_b7_sets_are_read_from_the_saved_copy_warmed_by_the_job(make_client, catalog):
    from cardbot.web.browse import warm_series

    client, sessions = logged(make_client)
    assert asyncio.run(warm_series(sessions, catalog, ("en",))) == 1
    catalog.calls.clear()
    data = client.get("/api/sets?lang=en").json()
    assert data["series"] and catalog.calls == []                    # nessuna richiesta al catalogo


def test_b7_first_open_without_a_copy_saves_it_and_a_stale_copy_is_refreshed_in_background(make_client, catalog):
    from cardbot.db import JobState, utcnow

    client, sessions = logged(make_client)
    first = client.get("/api/sets?lang=en").json()
    assert any(c.startswith("en/series/") for c in catalog.calls)
    catalog.calls.clear()
    assert client.get("/api/sets?lang=en").json() == first and catalog.calls == []
    with sessions() as s:                                            # copia di due giorni fa
        s.get(JobState, "catalog_series:en").updated_at = utcnow() - timedelta(days=2)
        s.commit()
    assert client.get("/api/sets?lang=en").json()["series"] == first["series"]   # risponde subito con la copia
    assert any(c.startswith("en/series/") for c in catalog.calls)    # e la rinfresca dopo


# --- prezzi e valori (logica di base) -----------------------------------------------------------------------

@pytest.mark.parametrize("pricing,variant,expected", [
    ({"trend": 3.456, "avg7": 9}, "normal", 3.46),
    ({"trend": 0, "avg7": 2.5}, "normal", 2.5),                         # trend 0 = nessun dato
    ({"trend": 0, "avg7": 0, "avg30": 0, "avg": 1.2}, "normal", 1.2),
    ({"trend": 1, "trend-holo": 6}, "reverse", 6.0),
    ({"trend": 0, "trend-holo": 6}, "holo", 6.0),                       # base vuoti: si usano i "-holo"
    ({}, "normal", None),
    (None, "normal", None),
])
def test_market_price(pricing, variant, expected):
    assert market_price(pricing, variant, True) == expected


def test_collection_totals_skip_unpriced_cards():
    items = [CollectionItem(card_id=f"x-{n}", catalog_lang="en", variant="normal", lang="it", unit_price=p, quantity=q)
             for n, (p, q) in enumerate([(2.5, 3), (None, 4), (0.1, 1)])]
    assert collection_totals(items) == {"value": 7.6, "cards": 8, "unique": 3, "unpriced": 1}
    assert collection_totals([]) == {"value": 0, "cards": 0, "unique": 0, "unpriced": 0}

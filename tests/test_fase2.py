"""Fase 2: migrazione dei dettagli delle carte, condizione/gradazione/acquisto, guadagno sulla spesa, foto personali."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from cardbot.app import Container, create_app
from cardbot.collections.service import purchase_totals
from cardbot.config import Settings
from cardbot.db import CollectionItem, make_session_factory
from cardbot.prices.service import PriceService
from cardbot.push import PushSender
from cardbot.recognition.matcher import CardMatcher
from tests.test_app_api import PIN, FakeFx, FakeReader, logged, make_client  # noqa: F401 (fixture)
from tests.test_friends import _add, _friend
from tests.test_graded import FakeGraded

ROOT = Path(__file__).resolve().parents[1]
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200


# --- migrazione 0008: le collezioni esistenti restano come prima ---------------------------------------------

def _alembic(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["url"] = url
    cfg.attributes["configure_logger"] = False
    return cfg


def test_migration_0008_keeps_existing_collections(tmp_path, catalog):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    cfg = _alembic(url)
    command.upgrade(cfg, "0007")
    engine = create_engine(url)
    with engine.begin() as conn:   # dati come li ha oggi la produzione (schema 0007)
        conn.execute(text("INSERT INTO users (id, wa_id, created_at) VALUES (1, '393330000000', '2026-11-01')"))
        conn.execute(text("INSERT INTO collections (id, user_id, name, created_at) VALUES (1, 1, 'Mia', '2026-11-01')"))
        conn.execute(text(
            "INSERT INTO collection_items (id, collection_id, card_id, catalog_lang, variant, lang, quantity, name, "
            "set_name, number_label, image, unit_price, shared_product, needs_review, added_at) VALUES "
            "(1, 1, 'sv03.5-006', 'en', 'holo', 'it', 2, 'Charizard ex', '151', '006/165', 'https://x/006.webp', "
            "8.13, 1, 0, '2026-11-02'),"
            "(2, 1, 'sv03.5-199', 'en', 'holo', 'ja', 1, 'Charizard ex', '151', '199/165', NULL, NULL, 1, 1, "
            "'2026-11-03')"))
    engine.dispose()

    command.upgrade(cfg, "head")

    settings = Settings(app_pin=PIN, allowed_wa_ids="393330000000", database_url=url, web_dist="/nonexistent")
    sessions = make_session_factory(create_engine(url))
    c = Container(settings, sessions, whatsapp=None, engine=None, catalog=catalog,
                  prices=PriceService(catalog, graded=FakeGraded()), matcher=CardMatcher(catalog),
                  reader=FakeReader(), fx=FakeFx(), push=PushSender(sessions))
    client = TestClient(create_app(c))
    assert client.post("/api/login", json={"pin": PIN}).status_code == 200
    assert client.get("/api/collections").json()["collections"] == [{
        "id": 1, "name": "Mia", "kind": "collection", "visibility": "friends", "show_values": False,
        "value": 16.26, "cards": 3, "unique": 2, "unpriced": 1}]
    d = client.get("/api/collections/1").json()
    rows = {i["card_id"]: i for i in d["items"]}
    assert (rows["sv03.5-006"]["quantity"], rows["sv03.5-006"]["lang"], rows["sv03.5-006"]["image"]) == \
        (2, "it", "https://x/006.webp")
    assert rows["sv03.5-199"]["needs_review"] is True and rows["sv03.5-199"]["unit_price"] is None
    for i in rows.values():   # le carte che c'erano partono da NM, senza gradazione né acquisto
        assert (i["condition"], i["grading_company"], i["grade"], i["purchase_price"], i["purchase_date"]) == \
            ("NM", None, None, None, None)
    assert d["purchase"] is None

    command.downgrade(cfg, "0007")   # e si torna indietro senza perdere le carte
    with create_engine(url).connect() as conn:
        assert conn.execute(text("SELECT count(*), sum(quantity) FROM collection_items")).one() == (2, 3)


# --- dettagli della copia: condizione, gradazione, acquisto ---------------------------------------------------

def test_details_are_saved_and_validated(make_client):
    client, sessions = logged(make_client)
    item = _add(client, qty=2)
    assert item["condition"] == "NM"
    url = f"/api/collection-items/{item['id']}/details"
    r = client.patch(url, json={"condition": "EX", "grading_company": "psa", "grade": "9,5",
                                "purchase_price": 4.999, "purchase_date": "2026-10-01"})
    assert r.status_code == 200, r.text
    got = r.json()["item"]
    assert (got["condition"], got["grading_company"], got["grade"], got["purchase_price"], got["purchase_date"]) == \
        ("EX", "PSA", "9.5", 5.0, "2026-10-01")
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    for bad in ({"condition": "XX"}, {"grading_company": "PSA"}, {"grade": "10"},
                {"grading_company": "Boh", "grade": "10"}, {"grading_company": "PSA", "grade": "11"},
                {"grading_company": "PSA", "grade": "9.3"}, {"purchase_price": -1}, {"purchase_date": tomorrow}):
        assert client.patch(url, json=bad).status_code == 422, bad
    # Un campo vuoto toglie il dato; il resto della riga non cambia.
    got = client.patch(url, json={"condition": "NM"}).json()["item"]
    assert (got["grading_company"], got["grade"], got["purchase_price"], got["quantity"]) == (None, None, None, 2)
    assert client.patch("/api/collection-items/999/details", json={}).status_code == 404


def test_details_of_someone_elses_card_are_not_reachable(make_client):
    owner, friend, _ = _friend(make_client)
    item = _add(owner)
    assert friend.patch(f"/api/collection-items/{item['id']}/details", json={"condition": "PO"}).status_code == 404


def test_purchase_totals_compare_only_cards_with_both_prices():
    def row(paid, now, qty=1):
        return CollectionItem(purchase_price=paid, unit_price=now, quantity=qty)
    assert purchase_totals([row(None, 10)]) is None
    t = purchase_totals([row(10, 15, qty=2), row(5, None), row(None, 100)])
    # Spesa 25 € in tutto; guadagno solo dove c'è anche il prezzo di oggi: 30 - 20.
    assert t == {"cards": 3, "spent": 25.0, "value": 30.0, "gain": 10.0, "gain_pct": 0.5, "unpriced": 1}
    assert purchase_totals([row(0, 3)])["gain_pct"] is None   # regalo: guadagno in euro, senza percentuale


def test_collection_shows_spend_and_gain(make_client):
    client, _ = logged(make_client)
    item = _add(client, qty=2)   # 8,13 € l'una
    client.patch(f"/api/collection-items/{item['id']}/details", json={"condition": "NM", "purchase_price": 5})
    d = client.get(f"/api/collections/{item['collection_id']}").json()
    assert d["purchase"] == {"cards": 2, "spent": 10.0, "value": 16.26, "gain": 6.26, "gain_pct": 0.626,
                             "unpriced": 0}


def test_friends_never_see_what_you_paid(make_client):
    owner, friend, _ = _friend(make_client)
    item = _add(owner)
    owner.patch(f"/api/collection-items/{item['id']}/details",
                json={"condition": "NM", "purchase_price": 3, "purchase_date": "2026-10-01"})
    f = friend.get("/api/friends").json()["friends"][0]
    owner.patch(f"/api/collections/{item['collection_id']}/privacy", json={"show_values": True})
    seen = friend.get(f"/api/friends/{f['id']}/collections/{item['collection_id']}").json()["items"][0]
    assert seen["unit_price"] == 8.13 and seen["purchase_price"] is None and seen["purchase_date"] is None
    for r in friend.get(f"/api/friends/{f['id']}/tradeable").json()["theirs"]:
        assert r["purchase_price"] is None and r["purchase_date"] is None


def test_csv_has_condition_grading_and_purchase(make_client):
    client, _ = logged(make_client)
    item = _add(client)
    client.patch(f"/api/collection-items/{item['id']}/details", json={
        "condition": "LP", "grading_company": "CGC", "grade": "10", "purchase_price": 7.5, "purchase_date": "2026-09-30"})
    text_ = client.get(f"/api/collections/{item['collection_id']}/export.csv").text
    header, row = text_.lstrip("﻿").strip().split("\r\n")
    cells = dict(zip(header.split(";"), row.split(";")))
    assert cells["Condizione"] == "Light Played" and cells["Gradazione"] == "CGC 10"
    assert cells["Prezzo d'acquisto (€)"] == "7,50" and cells["Acquistata il"] == "2026-09-30"


# --- foto personali ------------------------------------------------------------------------------------------

def test_uploaded_photo_wins_everywhere_and_is_served(make_client):
    client, _ = logged(make_client)
    item = _add(client)
    r = client.put("/api/custom-images/en/sv03.5-006", content=JPEG, headers={"content-type": "image/jpeg"})
    assert r.status_code == 200, r.text
    mine = r.json()["image"]
    assert mine.startswith("/api/custom-images/file/")
    card = client.get("/api/cards/en/sv03.5-006").json()
    assert card["image"] == mine and card["custom_image"] == mine and card["owned"][0]["image"] == mine
    assert client.get(f"/api/collections/{item['collection_id']}").json()["items"][0]["image"] == mine
    found = [x for x in client.get("/api/search?q=sv03.5-006").json()["cards"] if x["id"] == "sv03.5-006"]
    assert all(x["image"] == mine for x in found)
    photo = client.get(mine)
    assert photo.status_code == 200 and photo.content == JPEG and photo.headers["content-type"] == "image/jpeg"
    assert TestClient(client.app).get(mine).status_code == 401   # serve l'accesso
    # Una foto nuova cambia indirizzo (niente copia vecchia nella cache del telefono).
    again = client.put("/api/custom-images/en/sv03.5-006", content=PNG, headers={"content-type": "image/png"})
    assert again.json()["image"] != mine and client.get(mine).status_code == 404
    # Tolta la foto, torna quella del catalogo.
    assert client.delete("/api/custom-images/en/sv03.5-006").status_code == 200
    assert client.get("/api/cards/en/sv03.5-006").json()["image"].startswith("https://assets.tcgdex.net/")


def test_pasted_url_is_used_as_is(make_client):
    client, _ = logged(make_client)
    url = "https://example.org/mie-foto/charizard.jpg"
    r = client.put("/api/custom-images/en/sv03.5-006", json={"url": url})
    assert r.status_code == 200 and r.json()["image"] == url
    assert client.get("/api/cards/en/sv03.5-006").json()["image"] == url


@pytest.mark.parametrize("body,kind,status", [
    (b"GIF89a....", "image/gif", 415),
    (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/jpeg", 415),   # il tipo dichiarato non basta
    (b"\xff\xd8\xff" + b"\x00" * 1_600_000, "image/jpeg", 413),
    (b'{"url": "http://example.org/x.jpg"}', "application/json", 422),   # solo https
    (b'{"url": "javascript:alert(1)"}', "application/json", 422),
    (b'{"url": "https://exa mple.org/x.jpg"}', "application/json", 422),
])
def test_bad_photos_are_refused(make_client, body, kind, status):
    client, _ = logged(make_client)
    assert client.put("/api/custom-images/en/sv03.5-006", content=body, headers={"content-type": kind}).status_code == status


def test_photo_for_unknown_card_is_refused(make_client):
    client, _ = logged(make_client)
    r = client.put("/api/custom-images/en/nope-999", content=JPEG, headers={"content-type": "image/jpeg"})
    assert r.status_code == 404


def test_friend_sees_the_owners_photo_but_not_as_their_own(make_client):
    owner, friend, _ = _friend(make_client)
    item = _add(owner)
    mine = owner.put("/api/custom-images/en/sv03.5-006", content=JPEG,
                     headers={"content-type": "image/jpeg"}).json()["image"]
    f = friend.get("/api/friends").json()["friends"][0]
    seen = friend.get(f"/api/friends/{f['id']}/collections/{item['collection_id']}").json()["items"][0]
    assert seen["image"] == mine and friend.get(mine).status_code == 200
    assert friend.get("/api/cards/en/sv03.5-006").json()["image"] != mine


# --- catena delle foto: pokemontcg.io come ultima riserva ---------------------------------------------------

import httpx  # noqa: E402
import respx  # noqa: E402

from cardbot import images  # noqa: E402
from cardbot.images import PTCG_API, ImageResolver  # noqa: E402
from cardbot.web.cards import card_image  # noqa: E402
from cardbot.web.search import image_url  # noqa: E402


def _ptcg(*cards):
    return {"data": [{"id": f"{s}-{n}", "number": n, "set": {"id": s, "printedTotal": t},
                      "images": {"small": f"https://images.pokemontcg.io/{s}/{n}.png"}} for s, n, t in cards]}


@respx.mock
async def test_pokemontcg_keeps_only_the_card_of_the_set_with_the_same_printed_total():
    route = respx.get(PTCG_API).mock(return_value=httpx.Response(200, json=_ptcg(("mcd22", "1", 15), ("swsh1", "1", 202))))
    r = ImageResolver(httpx.AsyncClient())
    assert await r.pokemontcg("2022swsh-1", "Ledyba", "001", 15) == "https://images.pokemontcg.io/mcd22/1.png"
    assert 'number:1' in route.calls[0].request.url.params["q"]          # "001" -> 1, come su pokemontcg.io
    assert await r.pokemontcg("2022swsh-1", "Ledyba", "001", 15) is not None and route.call_count == 1  # in memoria


@respx.mock
async def test_pokemontcg_ambiguous_or_missing_gives_no_photo():
    respx.get(PTCG_API).mock(return_value=httpx.Response(200, json=_ptcg(("a", "5", 100), ("b", "5", 100))))
    r = ImageResolver(httpx.AsyncClient())
    assert await r.pokemontcg("x-5", "Pikachu", "5", 100) is None
    assert not r.unsure("x-5", "en")


@respx.mock
async def test_pokemontcg_errors_are_unsure_so_saved_photos_stay():
    respx.get(PTCG_API).mock(return_value=httpx.Response(502))
    r = ImageResolver(httpx.AsyncClient())
    assert await r.pokemontcg("x-5", "Pikachu", "5", 100) is None
    assert r.unsure("x-5", "en")      # _new_image non cancella la foto salvata


def test_pokemontcg_sizes():
    small = "https://images.pokemontcg.io/mcd22/1.png"
    assert image_url(small, "low") == small
    assert image_url(small, "high") == "https://images.pokemontcg.io/mcd22/1_hires.png"


class _Chain:
    """Catalogo per la catena: la carta inglese senza foto, quella italiana con o senza."""
    def __init__(self, it_image=None):
        self.it_image, self.asked = it_image, []

    async def get_card(self, lang, card_id):
        self.asked.append(lang)
        return {"id": card_id, "name": "Ledyba IT", "image": self.it_image} if lang == "it" else None


async def test_chain_order_tcgdex_other_language_then_scrydex_then_pokemontcg(monkeypatch):
    card = {"id": "2022swsh-1", "name": "Ledyba", "localId": "1", "image": None,
            "set": {"id": "2022swsh", "cardCount": {"official": 15}}}
    calls = []

    async def scrydex(card_id, lang):
        calls.append("scrydex")
        return None

    async def ptcg(card_id, name, number, total):
        calls.append(("ptcg", name, number, total))
        return "https://images.pokemontcg.io/mcd22/1.png"

    monkeypatch.setattr(images.resolver, "card", scrydex)
    monkeypatch.setattr(images.resolver, "pokemontcg", ptcg)
    # 1) TCGdex italiano ce l'ha: si ferma lì.
    assert await card_image(_Chain("https://assets.tcgdex.net/it/x/1"), "en", card) == "https://assets.tcgdex.net/it/x/1"
    assert calls == []
    # 2) Nessuno su TCGdex né Scrydex: pokemontcg.io con nome inglese, numero e totale stampato.
    assert await card_image(_Chain(), "en", card) == "https://images.pokemontcg.io/mcd22/1.png"
    assert calls == ["scrydex", ("ptcg", "Ledyba", "1", 15)]
    # 3) Le giapponesi non vanno su pokemontcg.io (non le ha).
    calls.clear()
    assert await card_image(_Chain(), "ja", {**card, "id": "M5-1"}) is None and calls == ["scrydex"]


def test_collection_items_carry_the_set_symbol_from_the_saved_set_list(make_client):
    from cardbot.web.browse import save_series

    client, sessions = logged(make_client)
    item = _add(client)
    with sessions() as s:
        save_series(s, "en", [{"id": "sv", "name": "Scarlatto e Violetto", "logo": None, "release_date": "2023",
                               "sets": [{"id": "sv03.5", "name": "151", "symbol": "https://assets.tcgdex.net/univ/sv/sv03.5/symbol.webp"}]}])
        s.commit()
    got = client.get(f"/api/collections/{item['collection_id']}").json()["items"][0]
    assert got["set_symbol"] == "https://assets.tcgdex.net/univ/sv/sv03.5/symbol.webp"

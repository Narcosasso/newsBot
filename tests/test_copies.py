"""Una riga per copia: la stessa carta raw e gradata (o in condizioni diverse) sta in righe separate.

Controlla migrazione 0009 (avanti e indietro), aggiunta, separazione di alcune copie, quantità, valore, grafico,
export CSV e scambi con gli amici quando la stessa carta ha più righe.
"""

from __future__ import annotations

import csv
import io
from datetime import timedelta

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from cardbot.app import Container, create_app
from cardbot.collections.service import today
from cardbot.config import Settings
from cardbot.db import CollectionItem, PriceHistory, make_session_factory
from cardbot.prices.service import PriceService
from cardbot.push import PushSender
from cardbot.recognition.matcher import CardMatcher
from tests.test_app_api import PIN, FakeFx, FakeReader, logged, make_client  # noqa: F401 (fixture)
from tests.test_fase2 import _alembic
from tests.test_friends import _friend, _ids
from tests.test_graded import FakeGraded

CARD = {"card_id": "sv03.5-006", "catalog_lang": "en", "variant": "holo", "lang": "it"}   # 8,13 € nelle fixture
PSA10 = {"grading_company": "PSA", "grade": "10"}


def put(client, quantity, **copy):
    r = client.put("/api/collection-items", json={**CARD, "quantity": quantity, **copy})
    assert r.status_code == 200, r.text
    return r.json()


def rows(sessions):
    with sessions() as s:
        return sorted((i.condition, i.grading_company, i.grade, i.quantity) for i in s.query(CollectionItem).all()
                      if i.collection.kind == "collection")


# --- migrazione 0009 -----------------------------------------------------------------------------------------

def test_migration_0009_keeps_collections_and_downgrade_merges_copies(tmp_path, catalog):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _alembic(url)
    command.upgrade(cfg, "0008")
    with create_engine(url).begin() as conn:
        conn.execute(text("INSERT INTO users (id, wa_id, created_at) VALUES (1, '393330000000', '2026-11-01')"))
        conn.execute(text("INSERT INTO collections (id, user_id, name, created_at) VALUES (1, 1, 'Mia', '2026-11-01')"))
        conn.execute(text(
            "INSERT INTO collection_items (id, collection_id, card_id, catalog_lang, variant, lang, quantity, name, "
            "unit_price, shared_product, needs_review, added_at, condition, grading_company, grade, purchase_price) "
            "VALUES (1, 1, 'sv03.5-006', 'en', 'holo', 'it', 2, 'Charizard ex', 8.13, 1, 0, '2026-11-02', 'NM', "
            "NULL, NULL, 3.0), (2, 1, 'sv03.5-199', 'en', 'holo', 'it', 1, 'Charizard ex', 305.81, 1, 0, "
            "'2026-11-02', 'NM', 'PSA', '10', NULL)"))
    command.upgrade(cfg, "head")

    settings = Settings(app_pin=PIN, allowed_wa_ids="393330000000", database_url=url, web_dist="/nonexistent")
    sessions = make_session_factory(create_engine(url))
    client = TestClient(create_app(Container(
        settings, sessions, whatsapp=None, engine=None, catalog=catalog,
        prices=PriceService(catalog, graded=FakeGraded()), matcher=CardMatcher(catalog), reader=FakeReader(),
        fx=FakeFx(), push=PushSender(sessions))))
    assert client.post("/api/login", json={"pin": PIN}).status_code == 200
    d = client.get("/api/collections/1").json()
    assert (d["value"], d["cards"], d["unique"]) == (322.07, 3, 2)
    got = {i["card_id"]: (i["quantity"], i["condition"], i["grading_company"], i["grade"], i["purchase_price"])
           for i in d["items"]}
    assert got == {"sv03.5-006": (2, "NM", None, None, 3.0), "sv03.5-199": (1, "NM", "PSA", "10", None)}

    # Adesso la stessa carta può avere una riga raw e una gradata.
    put(client, 1, collection_id=1, **PSA10)
    assert rows(sessions) == [("NM", "", "", 2), ("NM", "PSA", "10", 1), ("NM", "PSA", "10", 1)]
    sessions.kw["bind"].dispose()

    # Indietro: le copie della stessa carta tornano in una riga sola, con la quantità sommata.
    command.downgrade(cfg, "0008")
    with create_engine(url).connect() as conn:
        assert conn.execute(text(
            "SELECT card_id, quantity, grading_company FROM collection_items ORDER BY card_id")).all() == [
            ("sv03.5-006", 3, None), ("sv03.5-199", 1, "PSA")]


# --- più righe della stessa carta ----------------------------------------------------------------------------

def test_raw_and_graded_copies_are_separate_rows(make_client):
    client, sessions = logged(make_client)
    put(client, 2)
    r = put(client, 1, **PSA10)
    assert rows(sessions) == [("NM", "", "", 2), ("NM", "PSA", "10", 1)]
    owned = {(o["grading_company"], o["quantity"]) for o in r["owned"]}
    assert owned == {(None, 2), ("PSA", 1)}
    # Cambiare la quantità di una riga non tocca l'altra; a 0 sparisce solo quella.
    put(client, 3)
    put(client, 0, **PSA10)
    assert rows(sessions) == [("NM", "", "", 3)]
    assert client.put("/api/collection-items", json={**CARD, "quantity": 1, "grading_company": "PSA"}).status_code == 422


def test_some_copies_can_be_split_off_and_collisions_are_refused(make_client):
    client, sessions = logged(make_client)
    item = put(client, 3)["item"]
    url = f"/api/collection-items/{item['id']}/details"
    # Ne ho 3 e ne faccio gradare 1: due righe, il totale non cambia.
    r = client.patch(url, json={"condition": "NM", **PSA10, "purchase_price": 40, "copies": 1})
    assert r.status_code == 200, r.text
    assert rows(sessions) == [("NM", "", "", 2), ("NM", "PSA", "10", 1)]
    assert r.json()["item"]["purchase_price"] == 40 and len(r.json()["owned"]) == 2
    with sessions() as s:
        raw = s.query(CollectionItem).filter_by(grading_company="").one()
        assert raw.purchase_price is None and raw.unit_price == 8.13   # la riga di partenza resta com'era
    # Trasformare la raw in una PSA 10 che c'è già: rifiutato, niente doppioni.
    assert client.patch(url, json={"condition": "NM", **PSA10}).status_code == 409
    assert client.patch(url, json={"condition": "NM", "copies": 1}).status_code == 422   # nulla da separare
    assert client.patch(url, json={"condition": "EX", "copies": 5}).status_code == 422
    # Tutte le copie di una riga cambiano insieme se non si dice quante.
    assert client.patch(url, json={"condition": "LP"}).status_code == 200
    assert rows(sessions) == [("LP", "", "", 2), ("NM", "PSA", "10", 1)]


def test_totals_chart_and_csv_with_several_rows_of_the_same_card(make_client):
    client, sessions = logged(make_client)
    item = put(client, 2)["item"]
    put(client, 1, **PSA10)
    with sessions() as s:   # storico: ieri 7 €
        s.add(PriceHistory(id_product=s.get(CollectionItem, item["id"]).id_product or 1, fields="base",
                           day=today() - timedelta(days=1), trend=7.0))
        for i in s.query(CollectionItem).all():
            i.id_product = i.id_product or 1
        s.commit()
    d = client.get(f"/api/collections/{item['collection_id']}").json()
    assert (d["cards"], d["unique"], d["value"]) == (3, 1, 24.39)
    assert len(d["items"]) == 2
    assert d["history"][-1]["value"] == d["value"]            # l'ultimo punto è il totale in alto
    assert d["history"][0]["value"] == 21.0                    # 3 copie a 7 € ieri
    listed = client.get("/api/collections").json()["collections"][0]
    assert (listed["cards"], listed["unique"]) == (3, 1)

    text_ = client.get(f"/api/collections/{item['collection_id']}/export.csv").text
    lines = list(csv.DictReader(io.StringIO(text_.lstrip("﻿")), delimiter=";"))
    assert sorted((r["Gradazione"], r["Quantità"], r["Valore (€)"]) for r in lines) == [("", "2", "16,26"),
                                                                                        ("PSA 10", "1", "8,13")]


def test_trading_the_graded_copy_moves_that_copy_only(make_client):
    owner, friend, sessions = _friend(make_client)
    put(owner, 2)
    psa = put(owner, 1, **PSA10)["item"]
    owner.patch(f"/api/collection-items/{psa['id']}/details",
                json={"condition": "NM", **PSA10, "purchase_price": 50, "purchase_date": "2026-10-01"})
    friend_raw = put(friend, 1)["item"]                         # Marco ha già una raw: la PSA non ci si somma
    marco = _ids(sessions)["Marco"]
    t = owner.post("/api/trades", json={"friend_id": marco, "give": [{"item_id": psa["id"], "quantity": 1}],
                                         "take": []}).json()["trade"]
    assert t["give"][0]["grading_company"] == "PSA" and t["give"][0]["grade"] == "10"
    friend.post(f"/api/trades/{t['id']}/accept")
    owner.post(f"/api/trades/{t['id']}/confirm")
    assert friend.post(f"/api/trades/{t['id']}/confirm").json()["trade"]["status"] == "completed"

    def held(uid_is_marco):
        with sessions() as s:
            return sorted((i.grading_company, i.quantity, i.purchase_price) for i in s.query(CollectionItem).all()
                          if (i.collection.user_id == marco) == uid_is_marco and i.collection.kind == "collection")
    assert held(False) == [("", 2, None)]                       # al proprietario resta la raw
    assert held(True) == [("", 1, None), ("PSA", 1, None)]      # a Marco arriva la PSA, senza il prezzo pagato
    assert friend_raw["quantity"] == 1

    assert owner.post(f"/api/trades/{t['id']}/undo").json()["trade"]["status"] == "undone"
    assert held(False) == [("", 2, None), ("PSA", 1, 50.0)]     # torna la PSA, con il suo prezzo d'acquisto
    assert held(True) == [("", 1, None)]
